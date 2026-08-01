"""Shot planning.

Calls a :class:`~tarih_video_factory.ports.text_planner.TextPlanner`, then independently
verifies the result against the ingested script. The planner is not trusted: a shot whose
narration is not a real slice of the script, or which points at a segment that does not exist,
is rejected — not repaired.
"""

from __future__ import annotations

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.db.repositories import ShotManifestRepository
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import ShotManifest
from tarih_video_factory.exceptions import PlanningError
from tarih_video_factory.exporters.manifest_exporter import (
    render_manifest,
    render_manifest_schema,
)
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.storage import Storage
from tarih_video_factory.ports.text_planner import ShotPlanRequest, ShotPlanResult, TextPlanner

__all__ = ["ShotPlanningService"]

_log = get_logger(__name__)


class ShotPlanningService:
    """Produces and persists a verified shot manifest."""

    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def plan(
        self,
        context: ProjectContext,
        document: ScriptDocument,
        planner: TextPlanner,
        *,
        manifest_version: int,
    ) -> ShotPlanResult:
        """Plan shots and persist the manifest.

        Raises:
            PlanningError: when the planner's output does not match the ingested script.
        """
        planning = context.channel.planning
        request = ShotPlanRequest(
            project_id=context.project.id,
            script=document,
            channel=context.channel,
            characters=context.characters,
            channel_config_hash=context.channel_config_hash,
            character_registry_hash=context.character_registry_hash,
            target_shot_seconds=planning.target_shot_seconds,
            min_shot_seconds=planning.min_shot_seconds,
            max_shot_seconds=planning.max_shot_seconds,
            max_shots=planning.max_shots,
            manifest_version=manifest_version,
        )

        result = planner.plan(request)
        self._verify(result.manifest, document, context)
        self._persist(context, result.manifest)

        _log.info(
            "plan.ready",
            project_id=context.project.id,
            provider=planner.metadata.name,
            model=planner.metadata.model,
            shots=len(result.manifest.shots),
            total_estimated_duration_ms=result.manifest.total_estimated_duration_ms,
            attempts=result.usage.attempts,
        )
        return result

    def load(self, context: ProjectContext) -> ShotManifest | None:
        """Return the latest persisted manifest, or ``None``."""
        with session_scope(context.engine) as session:
            return ShotManifestRepository(session).get_latest(context.project.id)

    def latest_version(self, context: ProjectContext) -> int:
        """Return the highest stored manifest version, or 0."""
        with session_scope(context.engine) as session:
            return ShotManifestRepository(session).latest_version(context.project.id)

    def save(self, context: ProjectContext, manifest: ShotManifest) -> None:
        """Persist a mutated manifest and refresh its exported JSON."""
        self._persist(context, manifest)

    # -- verification ----------------------------------------------------------------------------

    @staticmethod
    def _verify(manifest: ShotManifest, document: ScriptDocument, context: ProjectContext) -> None:
        """Check the plan against the script and configuration it claims to derive from."""
        if manifest.script_hash != document.script_hash:
            raise PlanningError(
                "the plan was produced from a different script than the one ingested"
            )
        if manifest.channel_config_hash != context.channel_config_hash:
            raise PlanningError("the plan was produced from a different channel configuration")
        if manifest.character_registry_hash != context.character_registry_hash:
            raise PlanningError("the plan was produced from a different character registry")

        known_segments = {segment.id for segment in document.segments}
        known_characters = set(context.characters.ids)
        text = document.normalized_text

        for shot in manifest.ordered_shots:
            missing = [sid for sid in shot.script_segment_ids if sid not in known_segments]
            if missing:
                raise PlanningError(f"{shot.id}: references unknown segments {', '.join(missing)}")

            if shot.script_char_end > len(text):
                raise PlanningError(f"{shot.id}: character range extends past the script")

            expected = text[shot.script_char_start : shot.script_char_end].strip()
            if _collapse(expected) != _collapse(shot.narration_text):
                raise PlanningError(
                    f"{shot.id}: narration_text is not the script slice "
                    f"[{shot.script_char_start}:{shot.script_char_end}]. The planner must not "
                    "invent, rewrite or translate narration."
                )

            unknown = [cid for cid in shot.characters if cid not in known_characters]
            if unknown:
                raise PlanningError(
                    f"{shot.id}: references characters that are not in the registry: "
                    f"{', '.join(unknown)}"
                )

            for character_id in shot.characters:
                character = context.characters.get(character_id)
                if character is None:  # pragma: no cover - guarded above
                    continue
                if not character.is_alive_in_year(shot.historical_period.year_start):
                    raise PlanningError(
                        f"{shot.id}: {character.display_name} cannot appear in "
                        f"{shot.historical_period.year_start} "
                        f"(b. {character.birth_year}, d. {character.death_year})"
                    )

    def _persist(self, context: ProjectContext, manifest: ShotManifest) -> None:
        with session_scope(context.engine) as session:
            ShotManifestRepository(session).save(manifest)
        self._storage.write_text(
            context.layout.planning_dir / "shot_manifest.json", render_manifest(manifest)
        )
        self._storage.write_text(
            context.layout.planning_dir / "shot_manifest.schema.json", render_manifest_schema()
        )


def _collapse(text: str) -> str:
    """Collapse whitespace so that line wrapping does not count as a mismatch."""
    return " ".join(text.split())
