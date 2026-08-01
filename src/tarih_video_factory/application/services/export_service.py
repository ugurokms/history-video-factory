"""Editor-facing export.

Produces the three artifacts an editor actually opens — ``shot_manifest.json``,
``shot_list.csv`` and ``edit_plan.html`` — from the same :class:`TimelineEntry` objects, so the
three can never disagree with each other.

Every timing is estimated and labelled as such.
"""

from __future__ import annotations

from dataclasses import dataclass

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.application.services.generation_service import (
    DEFERRED_STRATEGY_REASONS,
)
from tarih_video_factory.db.repositories import AssetRepository
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.asset import Asset
from tarih_video_factory.domain.enums import AssetStatus
from tarih_video_factory.domain.shot import ShotManifest
from tarih_video_factory.domain.timecode import ms_to_timecode
from tarih_video_factory.domain.timeline import TimelineEntry
from tarih_video_factory.exporters.csv_exporter import CsvTimelineExporter
from tarih_video_factory.exporters.html_exporter import HtmlEditPlanExporter
from tarih_video_factory.exporters.manifest_exporter import (
    render_compiled_prompts,
    render_manifest,
)
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.review_renderer import EditPlanModel, ReviewRenderer
from tarih_video_factory.ports.storage import Storage

__all__ = ["ExportResult", "ExportService"]

_log = get_logger(__name__)

CSV_FILENAME = "shot_list.csv"
MANIFEST_FILENAME = "shot_manifest.json"
EDIT_PLAN_FILENAME = "edit_plan.html"
PROMPTS_FILENAME = "compiled_prompts.json"


@dataclass(frozen=True)
class ExportResult:
    """Relative paths of everything the export stage wrote."""

    manifest_path: str
    csv_path: str
    edit_plan_path: str
    prompts_path: str
    entry_count: int


class ExportService:
    """Builds the timeline and writes the export artifacts."""

    def __init__(
        self,
        storage: Storage,
        clock: Clock,
        renderer: ReviewRenderer,
    ) -> None:
        self._storage = storage
        self._clock = clock
        self._renderer = renderer

    def build_timeline(
        self, context: ProjectContext, manifest: ShotManifest
    ) -> list[TimelineEntry]:
        """Project the manifest onto an estimated, frame-quantised timeline."""
        fps = context.channel.video.default_fps
        with session_scope(context.engine) as session:
            assets = AssetRepository(session).list_for_project(context.project.id)
        latest = _latest_ready_per_shot(assets)

        entries: list[TimelineEntry] = []
        for shot in manifest.ordered_shots:
            asset = latest.get(shot.id)
            asset_path = asset.delivery_path if asset else None
            if asset_path is None and shot.reuse_of_shot_id:
                source = latest.get(shot.reuse_of_shot_id)
                asset_path = source.delivery_path if source else None

            entries.append(
                TimelineEntry(
                    shot_id=shot.id,
                    sequence_number=shot.sequence_number,
                    start_ms=shot.estimated_start_ms,
                    end_ms=shot.estimated_end_ms,
                    start_timecode=ms_to_timecode(shot.estimated_start_ms, fps),
                    end_timecode=ms_to_timecode(shot.estimated_end_ms, fps),
                    duration_seconds=shot.estimated_duration_seconds,
                    fps=fps,
                    script_segment_ids=shot.script_segment_ids,
                    narration_text=shot.narration_text,
                    asset_type=shot.asset_type,
                    source_strategy=shot.source_strategy,
                    asset_path=asset_path,
                    visual_purpose=shot.visual_purpose.value,
                    motion_strategy=shot.motion_strategy,
                    transition_in=shot.transition_in,
                    transition_out=shot.transition_out,
                    approval_status=shot.approval_status,
                    qa_status=shot.qa_status,
                    timing_is_estimated=True,
                )
            )
        return entries

    def export(self, context: ProjectContext, manifest: ShotManifest) -> ExportResult:
        """Write the manifest, CSV, prompts and edit plan."""
        entries = self.build_timeline(context, manifest)
        layout = context.layout

        manifest_path = layout.exports_dir / MANIFEST_FILENAME
        csv_path = layout.exports_dir / CSV_FILENAME
        prompts_path = layout.prompts_dir / PROMPTS_FILENAME
        edit_plan_path = layout.review_dir / EDIT_PLAN_FILENAME

        self._storage.write_text(manifest_path, render_manifest(manifest))
        self._storage.write_text(csv_path, CsvTimelineExporter().render(entries))
        self._storage.write_text(prompts_path, render_compiled_prompts(manifest.shots))

        plan_model = EditPlanModel(
            project_slug=context.slug,
            project_title=context.project.title,
            channel_name=context.channel.channel.name,
            generated_at=self._clock.now().strftime("%Y-%m-%d %H:%M UTC"),
            fps=context.channel.video.default_fps,
            total_duration_label=_duration_label(manifest.total_estimated_duration_ms),
            manifest_version=manifest.version,
            editorial_rationale=manifest.editorial_rationale,
            # Relative to review/, so the link resolves when opened from the file system.
            csv_relative_path=f"../exports/{CSV_FILENAME}",
            entries=entries,
            deferred_notes=_deferred_notes(manifest),
        )
        self._storage.write_text(
            edit_plan_path, HtmlEditPlanExporter(plan_model, self._renderer).render(entries)
        )

        result = ExportResult(
            manifest_path=self._storage.relative(context.slug, manifest_path),
            csv_path=self._storage.relative(context.slug, csv_path),
            edit_plan_path=self._storage.relative(context.slug, edit_plan_path),
            prompts_path=self._storage.relative(context.slug, prompts_path),
            entry_count=len(entries),
        )
        _log.info(
            "export.finished",
            project_id=context.project.id,
            entries=len(entries),
            csv=result.csv_path,
            edit_plan=result.edit_plan_path,
        )
        return result


def _latest_ready_per_shot(assets: list[Asset]) -> dict[str, Asset]:
    latest: dict[str, Asset] = {}
    for asset in assets:
        if asset.status is not AssetStatus.READY:
            continue
        current = latest.get(asset.shot_id)
        if current is None or asset.version > current.version:
            latest[asset.shot_id] = asset
    return latest


def _deferred_notes(manifest: ShotManifest) -> list[str]:
    """Summarise which shots were planned but not produced automatically, and why."""
    grouped: dict[str, list[str]] = {}
    for shot in manifest.ordered_shots:
        if shot.is_generatable:
            continue
        reason = DEFERRED_STRATEGY_REASONS.get(shot.source_strategy, "bu plan otomatik üretilmez")
        grouped.setdefault(reason, []).append(shot.id)
    return [f"{', '.join(shot_ids)} — {reason}" for reason, shot_ids in sorted(grouped.items())]


def _duration_label(milliseconds: int) -> str:
    """Return a ``m dk s sn`` label for a duration."""
    total_seconds = milliseconds / 1000.0
    minutes, seconds = divmod(total_seconds, 60)
    if minutes:
        return f"{int(minutes)} dk {seconds:.1f} sn"
    return f"{seconds:.1f} sn"
