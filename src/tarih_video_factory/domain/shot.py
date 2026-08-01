"""The Shot and the ShotManifest — the central artifact of the pipeline.

Every prompt, image, QA result, review decision and timeline row is derived from or linked to a
:class:`Shot`. Nothing downstream may exist without one.
"""

from __future__ import annotations

import hashlib
import itertools
import re
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, RevalidatingModel, utc_now
from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetType,
    MotionStrategy,
    QAStatus,
    SourceStrategy,
    TransitionType,
    VisualPurpose,
)

__all__ = [
    "SHOT_ID_PATTERN",
    "CameraSpec",
    "CompiledPrompt",
    "CompositionSpec",
    "CropSpec",
    "HistoricalPeriod",
    "LightingSpec",
    "Shot",
    "ShotManifest",
    "VideoGenerationSpec",
    "compute_prompt_hash",
    "format_shot_id",
]

SHOT_ID_PATTERN = r"^S\d{3,}$"
_SHOT_ID_RE = re.compile(SHOT_ID_PATTERN)

#: Bumping this invalidates every cached prompt hash and therefore every cached asset.
CURRENT_PROMPT_VERSION = "p1"


def format_shot_id(sequence_number: int) -> str:
    """Return the human-readable shot id for a 1-based sequence number (``1 -> 'S001'``)."""
    if sequence_number < 1:
        raise ValueError("sequence_number must be >= 1")
    return f"S{sequence_number:03d}"


def compute_prompt_hash(
    *,
    prompt_version: str,
    canonical_prompt: str,
    negative_constraints: list[str],
    reference_image_paths: list[str],
) -> str:
    """Return the deterministic SHA-256 identity of a compiled prompt.

    Constraint and reference ordering must not affect the hash, so both lists are sorted. The
    hash drives generation caching: identical inputs must never trigger a second paid call.
    """
    digest = hashlib.sha256()
    digest.update(prompt_version.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(canonical_prompt.encode("utf-8"))
    digest.update(b"\x00")
    for constraint in sorted(negative_constraints):
        digest.update(constraint.encode("utf-8"))
        digest.update(b"\x1f")
    digest.update(b"\x00")
    for path in sorted(reference_image_paths):
        digest.update(path.encode("utf-8"))
        digest.update(b"\x1f")
    return digest.hexdigest()


class HistoricalPeriod(DomainModel):
    """When and where a shot is set."""

    label: str = Field(min_length=1, description="e.g. '1517, Saxony'.")
    year_start: int
    year_end: int
    region: str | None = None

    @model_validator(mode="after")
    def _check_years(self) -> HistoricalPeriod:
        if self.year_end < self.year_start:
            raise ValueError("year_end precedes year_start")
        return self


class CompositionSpec(DomainModel):
    """Framing intent for a shot."""

    framing: str = Field(default="centred single subject with clear negative space")
    subject_placement: str | None = None
    depth: str | None = Field(default=None, description="Foreground/midground/background notes.")
    primary_focal_elements: int = Field(default=1, ge=1, le=6)
    notes: list[str] = Field(default_factory=list)


class CameraSpec(DomainModel):
    """Virtual camera intent for a shot."""

    shot_size: str = Field(default="medium shot")
    angle: str = Field(default="eye level")
    lens: str | None = Field(default=None, description="e.g. '35mm'.")
    depth_of_field: str | None = None


class LightingSpec(DomainModel):
    """Lighting intent for a shot."""

    key: str = Field(default="single directional key light")
    mood: str = Field(default="solemn")
    time_of_day: str | None = None
    palette_hints: list[str] = Field(default_factory=list)


class CropSpec(DomainModel):
    """Normalised crop rectangle used when a shot reuses an earlier image."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(gt=0.0, le=1.0)
    height: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _check_bounds(self) -> CropSpec:
        if self.x + self.width > 1.0 + 1e-9:
            raise ValueError("crop exceeds the right edge of the source image")
        if self.y + self.height > 1.0 + 1e-9:
            raise ValueError("crop exceeds the bottom edge of the source image")
        return self


class VideoGenerationSpec(DomainModel):
    """Requested image-to-video treatment.

    Recorded as intent only in v0.1 — no ``VideoProvider`` adapter exists yet.
    """

    motion_description: str = Field(min_length=1)
    duration_seconds: float = Field(gt=0.0, le=20.0)
    source_asset_hint: str | None = Field(
        default=None, description="Shot id whose still should be animated."
    )
    justification: str = Field(
        min_length=1, description="Why motion adds narrative value for this shot."
    )


class CompiledPrompt(DomainModel):
    """Deterministic output of the prompt compiler."""

    canonical_prompt: str = Field(min_length=1, description="Provider-neutral English prompt.")
    provider_prompt: str = Field(min_length=1)
    negative_constraints: list[str] = Field(default_factory=list)
    reference_image_paths: list[str] = Field(default_factory=list)
    prompt_version: str = CURRENT_PROMPT_VERSION
    prompt_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_provider: str
    compiled_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_hash(self) -> CompiledPrompt:
        expected = compute_prompt_hash(
            prompt_version=self.prompt_version,
            canonical_prompt=self.canonical_prompt,
            negative_constraints=self.negative_constraints,
            reference_image_paths=self.reference_image_paths,
        )
        if expected != self.prompt_hash:
            raise ValueError("prompt_hash does not match the compiled prompt contents")
        return self


class Shot(DomainModel):
    """One visual beat of the documentary."""

    id: str = Field(pattern=SHOT_ID_PATTERN, description="Human-readable id such as S001.")
    uid: UUID = Field(default_factory=uuid4)
    sequence_number: int = Field(ge=1)

    # --- link back to the source script -------------------------------------------------
    script_segment_ids: list[str] = Field(min_length=1)
    narration_text: str = Field(min_length=1)
    script_char_start: int = Field(ge=0)
    script_char_end: int = Field(gt=0)

    # --- estimated timing (never measured in v0.1) --------------------------------------
    estimated_start_ms: int = Field(ge=0)
    estimated_end_ms: int = Field(gt=0)
    estimated_duration_ms: int = Field(gt=0)

    # --- editorial intent ----------------------------------------------------------------
    visual_purpose: VisualPurpose
    asset_type: AssetType
    source_strategy: SourceStrategy
    characters: list[str] = Field(default_factory=list)
    setting: str = Field(min_length=1)
    historical_period: HistoricalPeriod
    historical_constraints: list[str] = Field(default_factory=list)
    composition: CompositionSpec = Field(default_factory=CompositionSpec)
    camera: CameraSpec = Field(default_factory=CameraSpec)
    lighting: LightingSpec = Field(default_factory=LightingSpec)
    channel_style_tags: list[str] = Field(default_factory=list)
    on_screen_text: str | None = Field(
        default=None,
        description=(
            "Turkish text that must appear in the frame, verbatim. Set only for text cards and "
            "similar deliberate typography; suppresses the 'no text' negative constraints."
        ),
    )
    visual_direction_notes: list[str] = Field(
        default_factory=list,
        description="Interpretation by the planner. Visual direction, NOT historical fact.",
    )

    # --- prompt and motion ---------------------------------------------------------------
    prompt: CompiledPrompt | None = None
    negative_constraints: list[str] = Field(default_factory=list)
    motion_strategy: MotionStrategy = MotionStrategy.STATIC
    video_generation: VideoGenerationSpec | None = None
    transition_in: TransitionType = TransitionType.CUT
    transition_out: TransitionType = TransitionType.CUT

    # --- reuse ---------------------------------------------------------------------------
    reuse_of_shot_id: str | None = Field(default=None, pattern=SHOT_ID_PATTERN)
    reuse_crop: CropSpec | None = None

    # --- downstream state ------------------------------------------------------------------
    asset_ids: list[UUID] = Field(default_factory=list)
    qa_status: QAStatus = QAStatus.PENDING
    approval_status: ApprovalStatus = ApprovalStatus.PENDING
    requires_human_approval: bool = False

    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _derive_duration(cls, data: object) -> object:
        """Fill ``estimated_duration_ms`` from the start/end pair when it is omitted."""
        if isinstance(data, dict) and data.get("estimated_duration_ms") is None:
            start, end = data.get("estimated_start_ms"), data.get("estimated_end_ms")
            if isinstance(start, int) and isinstance(end, int):
                data = {**data, "estimated_duration_ms": end - start}
        return data

    @model_validator(mode="after")
    def _check_invariants(self) -> Shot:
        if self.id != format_shot_id(self.sequence_number):
            raise ValueError(
                f"{self.id}: id does not match sequence_number {self.sequence_number} "
                f"(expected {format_shot_id(self.sequence_number)})"
            )
        if self.estimated_end_ms <= self.estimated_start_ms:
            raise ValueError(f"{self.id}: estimated_end_ms must exceed estimated_start_ms")
        if self.estimated_duration_ms != self.estimated_end_ms - self.estimated_start_ms:
            raise ValueError(f"{self.id}: estimated_duration_ms is inconsistent with start/end")
        if self.script_char_end <= self.script_char_start:
            raise ValueError(f"{self.id}: script_char_end must exceed script_char_start")

        if self.source_strategy is SourceStrategy.REUSE:
            if self.reuse_of_shot_id is None:
                raise ValueError(f"{self.id}: REUSE requires reuse_of_shot_id")
            if self.reuse_of_shot_id == self.id:
                raise ValueError(f"{self.id}: a shot cannot reuse itself")
        elif self.reuse_of_shot_id is not None:
            raise ValueError(f"{self.id}: reuse_of_shot_id is only valid with SourceStrategy.REUSE")

        if self.source_strategy is SourceStrategy.MAP_RENDER and self.asset_type not in {
            AssetType.HISTORICAL_MAP,
            AssetType.GENERATED_MAP,
        }:
            raise ValueError(f"{self.id}: MAP_RENDER requires a map asset type")

        if (
            self.source_strategy is SourceStrategy.ARCHIVE_SEARCH
            and not self.requires_human_approval
        ):
            raise ValueError(f"{self.id}: archival shots always require human approval")

        if self.motion_strategy is MotionStrategy.AI_VIDEO and self.video_generation is None:
            raise ValueError(f"{self.id}: AI_VIDEO motion requires a video_generation spec")

        return self

    @property
    def is_generatable(self) -> bool:
        """Return whether this shot may be sent to an image provider.

        Only ``GENERATE`` shots qualify. Archival material must be researched and licensed, and
        maps must be rendered deterministically — a generative model is never authoritative for
        historical geography or document wording.
        """
        return self.source_strategy is SourceStrategy.GENERATE

    @property
    def estimated_duration_seconds(self) -> float:
        """Return the estimated duration in seconds."""
        return self.estimated_duration_ms / 1000.0


class ShotManifest(RevalidatingModel):
    """The ordered set of shots for one project, tied to exact input hashes."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    version: int = Field(default=1, ge=1)
    script_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    channel_config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    character_registry_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    planner_provider: str
    planner_model: str | None = None
    editorial_rationale: str = Field(
        default="",
        description="Concise, user-facing rationale. Never chain-of-thought.",
    )
    shots: list[Shot] = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_sequence(self) -> ShotManifest:
        ordered = sorted(self.shots, key=lambda s: s.sequence_number)
        if [s.sequence_number for s in ordered] != list(range(1, len(ordered) + 1)):
            raise ValueError("shot sequence numbers must be contiguous and start at 1")
        if len({s.id for s in self.shots}) != len(self.shots):
            raise ValueError("shot ids must be unique")

        for previous, current in itertools.pairwise(ordered):
            if current.estimated_start_ms != previous.estimated_end_ms:
                raise ValueError(
                    f"{current.id}: estimated_start_ms must continue from {previous.id} "
                    f"({previous.estimated_end_ms} != {current.estimated_start_ms})"
                )

        known = {s.id for s in self.shots}
        position = {s.id: s.sequence_number for s in self.shots}
        for shot in self.shots:
            if shot.reuse_of_shot_id is None:
                continue
            if shot.reuse_of_shot_id not in known:
                raise ValueError(f"{shot.id}: reuses unknown shot {shot.reuse_of_shot_id}")
            if position[shot.reuse_of_shot_id] >= shot.sequence_number:
                raise ValueError(f"{shot.id}: may only reuse an earlier shot")
        return self

    @property
    def total_estimated_duration_ms(self) -> int:
        """Return the summed estimated duration of every shot."""
        return sum(shot.estimated_duration_ms for shot in self.shots)

    @property
    def ordered_shots(self) -> list[Shot]:
        """Return shots in sequence order."""
        return sorted(self.shots, key=lambda s: s.sequence_number)

    def shot_by_id(self, shot_id: str) -> Shot | None:
        """Return the shot with ``shot_id``, or ``None``."""
        return next((s for s in self.shots if s.id == shot_id), None)

    @property
    def generatable_shots(self) -> list[Shot]:
        """Return only the shots an image provider may be called for."""
        return [s for s in self.ordered_shots if s.is_generatable]
