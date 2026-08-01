"""OpenAI shot planner.

Uses the Responses API with strict structured outputs (``client.responses.parse`` with a
Pydantic ``text_format``), which is the bounded structured transformation this stage needs.

The model is asked for **visual intent and character ranges only**. It never returns narration
text, never returns timings and never returns the final image prompt:

* narration is sliced out of the ingested script by offset, so it cannot be invented;
* timings are computed by :mod:`tarih_video_factory.domain.timing`, not by the model;
* the provider prompt is produced afterwards by the deterministic prompt compiler.

Output that fails validation is retried a bounded number of times with a corrective
instruction, then fails hard. It is never silently repaired.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from tarih_video_factory.adapters.openai.client import (
    build_openai_client,
    call_with_retry,
    sanitize_provider_error,
)
from tarih_video_factory.config import Settings
from tarih_video_factory.domain.enums import (
    AssetType,
    MotionStrategy,
    SourceStrategy,
    TransitionType,
    VisualPurpose,
)
from tarih_video_factory.domain.shot import (
    CameraSpec,
    CompositionSpec,
    CropSpec,
    HistoricalPeriod,
    LightingSpec,
    Shot,
    ShotManifest,
    VideoGenerationSpec,
    format_shot_id,
)
from tarih_video_factory.domain.timing import estimate_duration_ms
from tarih_video_factory.exceptions import PlanningError
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata
from tarih_video_factory.ports.text_planner import PlannerUsage, ShotPlanRequest, ShotPlanResult
from tarih_video_factory.prompts import render_prompt_template

__all__ = ["OpenAITextPlanner", "ShotPlanDraft"]

_log = get_logger(__name__)


class _StrictModel(BaseModel):
    """Base for structured-output models.

    Strict structured outputs require every field to be present, so optional values are typed
    as ``X | None`` rather than given defaults.
    """

    model_config = ConfigDict(extra="forbid")


class ShotDraft(_StrictModel):
    """Visual intent for one shot, as returned by the model."""

    segment_ids: list[str]
    narration_char_start: int
    narration_char_end: int
    visual_purpose: VisualPurpose
    asset_type: AssetType
    source_strategy: SourceStrategy
    characters: list[str]
    setting: str
    period_label: str
    year_start: int
    year_end: int
    region: str | None
    historical_constraints: list[str]
    composition_framing: str
    composition_depth: str | None
    primary_focal_elements: int
    camera_shot_size: str
    camera_angle: str
    camera_lens: str | None
    lighting_key: str
    lighting_mood: str
    motion_strategy: MotionStrategy
    video_motion_description: str | None
    video_duration_seconds: float | None
    video_justification: str | None
    reuse_of_shot_index: int | None
    requires_human_approval: bool
    visual_direction_notes: list[str]


class ShotPlanDraft(_StrictModel):
    """The complete structured response."""

    editorial_rationale: str
    shots: list[ShotDraft]


class OpenAITextPlanner:
    """Plans shots with an OpenAI model behind the ``TextPlanner`` port."""

    def __init__(self, settings: Settings, *, client: Any | None = None) -> None:
        self._settings = settings
        self._client = client
        self._metadata = ProviderMetadata(
            name="openai",
            model=settings.openai_text_model,
            version="1",
            requires_credentials=True,
            is_billable=True,
        )

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        return self._metadata

    def health_check(self) -> ProviderHealth:
        """Check configuration only. Never makes a billable call."""
        if not self._settings.has_openai_credentials:
            return ProviderHealth(healthy=False, detail="OPENAI_API_KEY is not set")
        return ProviderHealth(
            healthy=True, detail=f"configured for {self._settings.openai_text_model}"
        )

    def plan(self, request: ShotPlanRequest) -> ShotPlanResult:
        """Plan shots, validating the model's output and retrying a bounded number of times."""
        client = self._client or build_openai_client(self._settings)
        system_prompt = render_prompt_template(
            "shot_planner_system.md",
            target_shot_seconds=request.target_shot_seconds,
            min_shot_seconds=request.min_shot_seconds,
            max_shot_seconds=request.max_shot_seconds,
            max_shots=request.max_shots,
        )
        narratable = self._narratable_bounds(request)
        user_prompt = render_prompt_template(
            "shot_planner_user.md",
            channel=request.channel,
            characters=request.characters,
            segments=request.script.segments,
            script_text=request.script.normalized_text,
            narratable_start=narratable[0],
            narratable_end=narratable[1],
        )

        correction: str | None = None
        total_input = total_output = 0
        request_id: str | None = None

        for attempt in range(1, self._settings.planner_max_attempts + 1):
            messages: list[dict[str, str]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            if correction is not None:
                messages.append({"role": "user", "content": correction})

            response, retries = call_with_retry(
                lambda messages=messages: client.responses.parse(  # type: ignore[misc]  # bound per attempt
                    model=self._settings.openai_text_model,
                    input=messages,
                    text_format=ShotPlanDraft,
                ),
                provider="openai",
                model=self._settings.openai_text_model,
                max_attempts=self._settings.openai_max_retries + 1,
                operation_name="responses.parse",
            )

            usage = getattr(response, "usage", None)
            total_input += int(getattr(usage, "input_tokens", 0) or 0)
            total_output += int(getattr(usage, "output_tokens", 0) or 0)
            request_id = getattr(response, "id", None) or request_id

            draft = getattr(response, "output_parsed", None)
            if draft is None:
                correction = (
                    "Your previous response could not be parsed into the required schema. "
                    "Return the structured object exactly as specified."
                )
                _log.warning("planner.unparsed", attempt=attempt, retries=retries)
                continue

            try:
                manifest = self._to_manifest(draft, request)
            except (PlanningError, ValidationError) as exc:
                correction = (
                    "Your previous plan was rejected for this reason:\n"
                    f"{sanitize_provider_error(exc)}\n"
                    "Produce a corrected plan. Character ranges must be ascending, "
                    "non-overlapping, inside the narratable range, and must reference existing "
                    "segment ids."
                )
                _log.warning("planner.invalid_plan", attempt=attempt, reason=str(exc)[:300])
                continue

            return ShotPlanResult(
                manifest=manifest,
                usage=PlannerUsage(
                    input_tokens=total_input or None,
                    output_tokens=total_output or None,
                    total_tokens=(total_input + total_output) or None,
                    request_id=request_id,
                    attempts=attempt,
                ),
            )

        raise PlanningError(
            f"the planner did not return a valid plan after "
            f"{self._settings.planner_max_attempts} attempts",
            details={"provider": "openai", "model": self._settings.openai_text_model},
        )

    # -- conversion ----------------------------------------------------------------------------

    @staticmethod
    def _narratable_bounds(request: ShotPlanRequest) -> tuple[int, int]:
        paragraphs = request.script.narration_segments
        if not paragraphs:
            raise PlanningError("the script contains no narratable paragraphs")
        return paragraphs[0].char_start, paragraphs[-1].char_end

    def _to_manifest(self, draft: ShotPlanDraft, request: ShotPlanRequest) -> ShotManifest:
        """Convert the model's structured intent into a validated manifest.

        Raises:
            PlanningError: when the draft violates a rule the schema cannot express.
        """
        if not draft.shots:
            raise PlanningError("the plan contains no shots")
        if len(draft.shots) > request.max_shots:
            raise PlanningError(
                f"the plan has {len(draft.shots)} shots, more than the configured maximum "
                f"of {request.max_shots}"
            )

        text = request.script.normalized_text
        known_segments = {segment.id for segment in request.script.segments}
        narratable_start, narratable_end = self._narratable_bounds(request)
        wpm = request.channel.video.estimated_words_per_minute

        shots: list[Shot] = []
        cursor_ms = 0
        previous_end = narratable_start

        for index, item in enumerate(draft.shots):
            label = f"shot {index + 1}"
            if item.narration_char_end <= item.narration_char_start:
                raise PlanningError(f"{label}: narration range is empty or reversed")
            if item.narration_char_start < narratable_start or item.narration_char_end > (
                narratable_end
            ):
                raise PlanningError(
                    f"{label}: range {item.narration_char_start}-{item.narration_char_end} "
                    f"lies outside the narratable range {narratable_start}-{narratable_end}"
                )
            if item.narration_char_start < previous_end:
                raise PlanningError(f"{label}: range overlaps or precedes the previous shot")

            missing = [sid for sid in item.segment_ids if sid not in known_segments]
            if missing:
                raise PlanningError(f"{label}: unknown segment ids {', '.join(missing)}")
            if not item.segment_ids:
                raise PlanningError(f"{label}: at least one segment id is required")

            unknown_characters = [
                cid for cid in item.characters if request.characters.get(cid) is None
            ]
            if unknown_characters:
                raise PlanningError(
                    f"{label}: unknown character ids {', '.join(unknown_characters)}"
                )

            narration = text[item.narration_char_start : item.narration_char_end].strip()
            if not narration:
                raise PlanningError(f"{label}: the selected range contains no text")

            duration_ms = estimate_duration_ms(narration, words_per_minute=wpm, ends_paragraph=True)
            reuse_id = (
                format_shot_id(item.reuse_of_shot_index + 1)
                if item.reuse_of_shot_index is not None
                and item.source_strategy is SourceStrategy.REUSE
                else None
            )
            if item.source_strategy is SourceStrategy.REUSE and reuse_id is None:
                raise PlanningError(f"{label}: REUSE requires reuse_of_shot_index")

            video = None
            if item.motion_strategy is MotionStrategy.AI_VIDEO:
                if not item.video_motion_description or not item.video_justification:
                    raise PlanningError(
                        f"{label}: AI_VIDEO requires a motion description and a justification"
                    )
                video = VideoGenerationSpec(
                    motion_description=item.video_motion_description,
                    duration_seconds=min(
                        max(item.video_duration_seconds or duration_ms / 1000.0, 0.5), 20.0
                    ),
                    source_asset_hint=format_shot_id(index + 1),
                    justification=item.video_justification,
                )

            shots.append(
                Shot(
                    id=format_shot_id(index + 1),
                    sequence_number=index + 1,
                    script_segment_ids=list(dict.fromkeys(item.segment_ids)),
                    narration_text=narration,
                    script_char_start=item.narration_char_start,
                    script_char_end=item.narration_char_end,
                    estimated_start_ms=cursor_ms,
                    estimated_end_ms=cursor_ms + duration_ms,
                    estimated_duration_ms=duration_ms,
                    visual_purpose=item.visual_purpose,
                    asset_type=item.asset_type,
                    source_strategy=item.source_strategy,
                    characters=item.characters,
                    setting=item.setting,
                    historical_period=HistoricalPeriod(
                        label=item.period_label,
                        year_start=item.year_start,
                        year_end=item.year_end,
                        region=item.region,
                    ),
                    historical_constraints=item.historical_constraints,
                    composition=CompositionSpec(
                        framing=item.composition_framing,
                        depth=item.composition_depth,
                        primary_focal_elements=max(
                            1,
                            min(
                                item.primary_focal_elements,
                                request.channel.visual_style.max_primary_focal_elements,
                            ),
                        ),
                    ),
                    camera=CameraSpec(
                        shot_size=item.camera_shot_size,
                        angle=item.camera_angle,
                        lens=item.camera_lens,
                    ),
                    lighting=LightingSpec(
                        key=item.lighting_key,
                        mood=item.lighting_mood,
                        palette_hints=[
                            *request.channel.visual_style.palette.shadows,
                            *request.channel.visual_style.palette.highlights,
                        ],
                    ),
                    channel_style_tags=request.channel.style_tags,
                    visual_direction_notes=item.visual_direction_notes,
                    motion_strategy=item.motion_strategy,
                    video_generation=video,
                    reuse_of_shot_id=reuse_id,
                    reuse_crop=(
                        CropSpec(x=0.15, y=0.10, width=0.70, height=0.70)
                        if reuse_id is not None
                        else None
                    ),
                    requires_human_approval=(
                        item.requires_human_approval
                        or item.source_strategy is SourceStrategy.ARCHIVE_SEARCH
                    ),
                    transition_in=(TransitionType.FADE_IN if index == 0 else TransitionType.CUT),
                    transition_out=(
                        TransitionType.FADE_OUT
                        if index == len(draft.shots) - 1
                        else TransitionType.CUT
                    ),
                )
            )
            cursor_ms += duration_ms
            previous_end = item.narration_char_end

        manifest = ShotManifest(
            project_id=request.project_id,
            version=request.manifest_version,
            script_hash=request.script.script_hash,
            channel_config_hash=request.channel_config_hash,
            character_registry_hash=request.character_registry_hash,
            planner_provider="openai",
            planner_model=self._settings.openai_text_model,
            editorial_rationale=draft.editorial_rationale.strip(),
            shots=shots,
        )
        return manifest.revalidate()
