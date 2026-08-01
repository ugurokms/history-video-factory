"""Human review.

v0.1 review is static by design: a self-contained Turkish HTML page plus a small
``review_decisions.json`` file the creator edits by hand and re-imports. No server, no
JavaScript framework, no authentication — and the page still works from ``file://``.
"""

from __future__ import annotations

from pathlib import Path

import orjson
from pydantic import ValidationError as PydanticValidationError

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.db.repositories import (
    AssetRepository,
    ReviewRepository,
    ShotManifestRepository,
)
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.asset import Asset
from tarih_video_factory.domain.enums import ApprovalStatus, AssetStatus, QAStatus
from tarih_video_factory.domain.qa import QAResult
from tarih_video_factory.domain.review import ReviewDecision, ReviewDecisionFile
from tarih_video_factory.domain.shot import Shot, ShotManifest
from tarih_video_factory.domain.timecode import ms_to_timecode
from tarih_video_factory.exceptions import ReviewError
from tarih_video_factory.exporters.manifest_exporter import render_json
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.image_processing import ImageProcessor
from tarih_video_factory.ports.review_renderer import (
    ReviewCharacterModel,
    ReviewPageModel,
    ReviewRenderer,
    ReviewShotModel,
    data_uri,
)
from tarih_video_factory.ports.storage import Storage

__all__ = ["DECISIONS_FILENAME", "REVIEW_FILENAME", "ImportedDecisions", "ReviewService"]

_log = get_logger(__name__)

REVIEW_FILENAME = "review.html"
DECISIONS_FILENAME = "review_decisions.json"
THUMBNAIL_WIDTH = 720


class ImportedDecisions:
    """Summary of a decisions import."""

    def __init__(self, applied: dict[str, ApprovalStatus], unchanged: list[str]) -> None:
        self.applied = applied
        self.unchanged = unchanged

    @property
    def count(self) -> int:
        """Return how many decisions changed a shot."""
        return len(self.applied)


class ReviewService:
    """Renders the review page and imports hand-edited decisions."""

    def __init__(
        self,
        storage: Storage,
        image_processor: ImageProcessor,
        clock: Clock,
        renderer: ReviewRenderer,
    ) -> None:
        self._storage = storage
        self._processor = image_processor
        self._clock = clock
        self._renderer = renderer

    def render(
        self,
        context: ProjectContext,
        manifest: ShotManifest,
        qa_results: list[QAResult],
        *,
        image_provider: str,
    ) -> tuple[str, str]:
        """Write ``review.html`` and a decisions template, returning both relative paths."""
        with session_scope(context.engine) as session:
            assets = AssetRepository(session).list_for_project(context.project.id)
        latest = _latest_ready_per_shot(assets)

        messages: dict[str, list[str]] = {}
        for result in qa_results:
            if result.status in {QAStatus.FAIL, QAStatus.WARN}:
                messages.setdefault(result.shot_id, []).append(
                    f"{result.check_name.value}: {result.message}"
                )

        fps = context.channel.video.default_fps
        shots = [
            self._shot_model(context, shot, latest.get(shot.id), messages.get(shot.id, []), fps)
            for shot in manifest.ordered_shots
        ]

        page = ReviewPageModel(
            project_slug=context.slug,
            project_title=context.project.title,
            channel_name=context.channel.channel.name,
            generated_at=self._clock.now().strftime("%Y-%m-%d %H:%M UTC"),
            manifest_version=manifest.version,
            planner_provider=manifest.planner_provider,
            image_provider=image_provider,
            script_hash=manifest.script_hash,
            channel_config_hash=manifest.channel_config_hash,
            character_registry_hash=manifest.character_registry_hash,
            total_duration_label=_duration_label(manifest.total_estimated_duration_ms),
            fps=fps,
            editorial_rationale=manifest.editorial_rationale,
            decisions_file_relative=DECISIONS_FILENAME,
            shots=shots,
        )

        review_path = context.layout.review_dir / REVIEW_FILENAME
        self._storage.write_text(review_path, self._renderer.render_review(page))
        decisions_path = self._write_decisions_template(context, manifest)

        _log.info(
            "review.rendered",
            project_id=context.project.id,
            shots=len(shots),
            path=review_path,
        )
        return (
            self._storage.relative(context.slug, review_path),
            self._storage.relative(context.slug, decisions_path),
        )

    # -- decisions -----------------------------------------------------------------------------

    def _write_decisions_template(self, context: ProjectContext, manifest: ShotManifest) -> Path:
        """Write the decisions template, preserving any decisions already recorded."""
        path = context.layout.review_dir / DECISIONS_FILENAME
        existing: dict[str, dict[str, str]] = {}
        if path.is_file():
            try:
                parsed = orjson.loads(path.read_bytes())
            except orjson.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict):
                existing = {key: value for key, value in parsed.items() if isinstance(value, dict)}

        payload = {
            shot.id: {
                "decision": existing.get(shot.id, {}).get("decision", shot.approval_status.value),
                "comment": existing.get(shot.id, {}).get("comment", ""),
            }
            for shot in manifest.ordered_shots
        }
        self._storage.write_text(path, render_json(payload))
        return path

    def import_decisions(
        self, context: ProjectContext, manifest: ShotManifest, decisions_path: Path
    ) -> ImportedDecisions:
        """Validate and apply a hand-edited decisions file.

        Raises:
            ReviewError: when the file is missing, malformed, or names an unknown shot or an
                invalid decision value.
        """
        if not decisions_path.is_file():
            raise ReviewError(f"decisions file not found: {decisions_path}")
        try:
            raw = orjson.loads(decisions_path.read_bytes())
        except orjson.JSONDecodeError as exc:
            raise ReviewError(f"decisions file is not valid JSON: {decisions_path}\n{exc}") from exc

        try:
            parsed = ReviewDecisionFile.model_validate(raw)
        except PydanticValidationError as exc:
            raise ReviewError(
                f"decisions file is invalid: {decisions_path}\n{exc}\n"
                "Each entry must look like: "
                '{"S001": {"decision": "APPROVED", "comment": ""}}'
            ) from exc

        known = {shot.id: shot for shot in manifest.shots}
        unknown = sorted(set(parsed.root) - set(known))
        if unknown:
            raise ReviewError(
                f"decisions file references unknown shots: {', '.join(unknown)}. "
                f"Known shots: {known and ', '.join(sorted(known))}"
            )

        applied: dict[str, ApprovalStatus] = {}
        unchanged: list[str] = []
        now = self._clock.now()

        with session_scope(context.engine) as session:
            reviews = ReviewRepository(session)
            manifests = ShotManifestRepository(session)
            for shot_id, entry in parsed.items():
                shot = known[shot_id]
                reviews.upsert(
                    ReviewDecision(
                        project_id=context.project.id,
                        shot_id=shot_id,
                        decision=entry.decision,
                        comment=entry.comment,
                        decided_at=now,
                    )
                )
                if shot.approval_status is entry.decision:
                    unchanged.append(shot_id)
                    continue
                shot.approval_status = entry.decision
                shot.updated_at = now
                manifests.upsert_shot(manifest, shot)
                applied[shot_id] = entry.decision

        _log.info(
            "review.decisions_imported",
            project_id=context.project.id,
            applied=len(applied),
            unchanged=len(unchanged),
        )
        return ImportedDecisions(applied, unchanged)

    def stored_decisions(self, context: ProjectContext) -> list[ReviewDecision]:
        """Return decisions already recorded in the database."""
        with session_scope(context.engine) as session:
            return ReviewRepository(session).list_for_project(context.project.id)

    # -- view models ---------------------------------------------------------------------------

    def _shot_model(
        self,
        context: ProjectContext,
        shot: Shot,
        asset: Asset | None,
        qa_messages: list[str],
        fps: int,
    ) -> ReviewShotModel:
        thumbnail = None
        relative_image = None
        if asset is not None and asset.delivery_path:
            absolute = context.layout.root / asset.delivery_path
            thumbnail = self._processor.thumbnail(absolute, max_width=THUMBNAIL_WIDTH)
            # Relative to review/, so the link works when the page is opened from the file system.
            relative_image = f"../{asset.delivery_path}"

        year = shot.historical_period.year_start
        characters = []
        for character_id in shot.characters:
            character = context.characters.get(character_id)
            if character is None:
                continue
            variant = character.variant_for_year(year)
            age = character.age_in_year(year)
            characters.append(
                ReviewCharacterModel(
                    id=character.id,
                    display_name=character.display_name,
                    variant_label=variant.label if variant else None,
                    reference_path=(
                        variant.reference_path
                        if variant and variant.reference_path
                        else character.primary_reference_path
                    ),
                    age_note=f"{year} yılında yaklaşık {age} yaşında" if age is not None else None,
                )
            )

        placeholder = None
        if asset is None:
            placeholder = (
                f"Kaynak stratejisi: {shot.source_strategy.value}. "
                "Bu plan için görsel bu sürümde otomatik üretilmez."
                if not shot.is_generatable
                else "Görsel henüz üretilmedi."
            )

        return ReviewShotModel(
            shot_id=shot.id,
            sequence_number=shot.sequence_number,
            narration_text=shot.narration_text,
            script_segment_ids=shot.script_segment_ids,
            start_timecode=ms_to_timecode(shot.estimated_start_ms, fps),
            end_timecode=ms_to_timecode(shot.estimated_end_ms, fps),
            duration_seconds=shot.estimated_duration_seconds,
            visual_purpose=shot.visual_purpose.value,
            asset_type=shot.asset_type,
            source_strategy=shot.source_strategy,
            motion_strategy=shot.motion_strategy,
            setting=shot.setting,
            period_label=shot.historical_period.label,
            image_data_uri=data_uri(thumbnail),
            image_relative_path=relative_image,
            placeholder_note=placeholder,
            canonical_prompt=shot.prompt.canonical_prompt if shot.prompt else None,
            provider_prompt=shot.prompt.provider_prompt if shot.prompt else None,
            negative_constraints=shot.negative_constraints,
            historical_constraints=shot.historical_constraints,
            visual_direction_notes=shot.visual_direction_notes,
            characters=characters,
            qa_status=shot.qa_status,
            qa_messages=qa_messages,
            approval_status=shot.approval_status,
            requires_human_approval=shot.requires_human_approval,
            reuse_of_shot_id=shot.reuse_of_shot_id,
        )


def _latest_ready_per_shot(assets: list[Asset]) -> dict[str, Asset]:
    latest: dict[str, Asset] = {}
    for asset in assets:
        if asset.status is not AssetStatus.READY:
            continue
        current = latest.get(asset.shot_id)
        if current is None or asset.version > current.version:
            latest[asset.shot_id] = asset
    return latest


def _duration_label(milliseconds: int) -> str:
    """Return a ``m dk s sn`` label for a duration."""
    total_seconds = milliseconds / 1000.0
    minutes, seconds = divmod(total_seconds, 60)
    if minutes:
        return f"{int(minutes)} dk {seconds:.1f} sn"
    return f"{seconds:.1f} sn"
