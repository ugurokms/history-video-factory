"""Repositories.

Each repository takes an open :class:`~sqlalchemy.orm.Session` and exposes intention-revealing
methods. Queries never leak upward, and every return value is a validated domain model — the
``payload`` JSON columns are a storage detail of this layer.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from tarih_video_factory.db.base import as_utc
from tarih_video_factory.db.models import (
    AssetRow,
    GenerationJobRow,
    PipelineRunRow,
    ProjectRow,
    QAResultRow,
    ReviewDecisionRow,
    ScriptDocumentRow,
    ScriptSegmentRow,
    ShotManifestRow,
    ShotRow,
    UsageRecordRow,
)
from tarih_video_factory.domain.asset import Asset
from tarih_video_factory.domain.enums import AssetStatus, WorkflowStatus
from tarih_video_factory.domain.jobs import GenerationJob, PipelineRun, UsageRecord
from tarih_video_factory.domain.project import Project
from tarih_video_factory.domain.qa import QAResult
from tarih_video_factory.domain.review import ReviewDecision
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import Shot, ShotManifest

__all__ = [
    "AssetRepository",
    "JobRepository",
    "PipelineRunRepository",
    "ProjectRepository",
    "QARepository",
    "ReviewRepository",
    "ScriptRepository",
    "ShotManifestRepository",
    "UsageRepository",
]


def _dump(model: Any) -> dict[str, Any]:
    """Return the JSON-safe payload for a domain model."""
    payload: dict[str, Any] = model.model_dump(mode="json")
    return payload


class ProjectRepository:
    """Reads and writes the single project row."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, project: Project) -> None:
        """Insert a new project."""
        self._session.add(
            ProjectRow(
                id=str(project.id),
                slug=project.slug,
                title=project.title,
                language=project.language,
                status=project.status.value,
                script_hash=project.script_hash,
                channel_config_hash=project.channel_config_hash,
                character_registry_hash=project.character_registry_hash,
                manifest_version=project.manifest_version,
                last_error_code=project.last_error_code,
                last_error_message=project.last_error_message,
                created_at=project.created_at,
                updated_at=project.updated_at,
            )
        )

    def get_by_slug(self, slug: str) -> Project | None:
        """Return the project with ``slug``, or ``None``."""
        row = self._session.scalar(select(ProjectRow).where(ProjectRow.slug == slug))
        return None if row is None else self._to_domain(row)

    def update(self, project: Project) -> None:
        """Persist changes to an existing project."""
        row = self._session.get(ProjectRow, str(project.id))
        if row is None:
            raise LookupError(f"project {project.slug} is not persisted")
        row.title = project.title
        row.status = project.status.value
        row.script_hash = project.script_hash
        row.channel_config_hash = project.channel_config_hash
        row.character_registry_hash = project.character_registry_hash
        row.manifest_version = project.manifest_version
        row.last_error_code = project.last_error_code
        row.last_error_message = project.last_error_message
        row.updated_at = project.updated_at

    @staticmethod
    def _to_domain(row: ProjectRow) -> Project:
        created = as_utc(row.created_at)
        updated = as_utc(row.updated_at)
        assert created is not None and updated is not None  # noqa: S101  # NOT NULL columns
        return Project(
            id=UUID(row.id),
            slug=row.slug,
            title=row.title,
            language=row.language,
            status=WorkflowStatus(row.status),
            script_hash=row.script_hash,
            channel_config_hash=row.channel_config_hash,
            character_registry_hash=row.character_registry_hash,
            manifest_version=row.manifest_version,
            last_error_code=row.last_error_code,
            last_error_message=row.last_error_message,
            created_at=created,
            updated_at=updated,
        )


class ScriptRepository:
    """Stores the ingested script document and its segments."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, document: ScriptDocument) -> None:
        """Insert or replace the document and its segment index."""
        existing = self._session.get(ScriptDocumentRow, str(document.id))
        if existing is not None:
            self._session.delete(existing)
            self._session.flush()

        self._session.execute(
            delete(ScriptSegmentRow).where(ScriptSegmentRow.document_id == str(document.id))
        )
        self._session.add(
            ScriptDocumentRow(
                id=str(document.id),
                project_id=str(document.project_id),
                script_hash=document.script_hash,
                source_path=document.source_path,
                language=document.language,
                word_count=document.word_count,
                char_count=document.char_count,
                payload=_dump(document),
                ingested_at=document.ingested_at,
            )
        )
        for segment in document.segments:
            self._session.add(
                ScriptSegmentRow(
                    id=str(uuid5(NAMESPACE_URL, f"tvf:segment:{document.id}:{segment.id}")),
                    project_id=str(document.project_id),
                    document_id=str(document.id),
                    segment_id=segment.id,
                    section_id=segment.section_id,
                    order_index=segment.order,
                    kind=segment.kind.value,
                    char_start=segment.char_start,
                    char_end=segment.char_end,
                    word_count=segment.word_count,
                    text=segment.text,
                )
            )

    def get_latest(self, project_id: UUID) -> ScriptDocument | None:
        """Return the most recently ingested document for a project."""
        row = self._session.scalar(
            select(ScriptDocumentRow)
            .where(ScriptDocumentRow.project_id == str(project_id))
            .order_by(ScriptDocumentRow.ingested_at.desc())
            .limit(1)
        )
        return None if row is None else ScriptDocument.model_validate(row.payload)


class ShotManifestRepository:
    """Stores manifests and their shots."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, manifest: ShotManifest) -> None:
        """Insert or replace a manifest version together with all of its shots."""
        validated = manifest.revalidate()
        existing = self._session.scalar(
            select(ShotManifestRow).where(
                ShotManifestRow.project_id == str(validated.project_id),
                ShotManifestRow.version == validated.version,
            )
        )
        if existing is not None:
            self._session.execute(delete(ShotRow).where(ShotRow.manifest_id == existing.id))
            self._session.delete(existing)
            self._session.flush()

        self._session.add(
            ShotManifestRow(
                id=str(validated.id),
                project_id=str(validated.project_id),
                version=validated.version,
                script_hash=validated.script_hash,
                channel_config_hash=validated.channel_config_hash,
                character_registry_hash=validated.character_registry_hash,
                planner_provider=validated.planner_provider,
                planner_model=validated.planner_model,
                shot_count=len(validated.shots),
                total_estimated_duration_ms=validated.total_estimated_duration_ms,
                editorial_rationale=validated.editorial_rationale,
                created_at=validated.created_at,
                updated_at=validated.updated_at,
            )
        )
        for shot in validated.ordered_shots:
            self._session.add(self._shot_row(validated, shot))

    def upsert_shot(self, manifest: ShotManifest, shot: Shot) -> None:
        """Persist a single mutated shot without rewriting the whole manifest."""
        row = self._session.scalar(
            select(ShotRow).where(
                ShotRow.manifest_id == str(manifest.id), ShotRow.shot_id == shot.id
            )
        )
        if row is None:
            self._session.add(self._shot_row(manifest, shot))
            return
        row.asset_type = shot.asset_type.value
        row.source_strategy = shot.source_strategy.value
        row.visual_purpose = shot.visual_purpose.value
        row.motion_strategy = shot.motion_strategy.value
        row.qa_status = shot.qa_status.value
        row.approval_status = shot.approval_status.value
        row.requires_human_approval = shot.requires_human_approval
        row.prompt_hash = shot.prompt.prompt_hash if shot.prompt else None
        row.version = shot.version
        row.payload = _dump(shot)
        row.updated_at = shot.updated_at

    def get_latest(self, project_id: UUID) -> ShotManifest | None:
        """Return the highest manifest version for a project."""
        row = self._session.scalar(
            select(ShotManifestRow)
            .where(ShotManifestRow.project_id == str(project_id))
            .order_by(ShotManifestRow.version.desc())
            .limit(1)
        )
        if row is None:
            return None
        shot_rows = self._session.scalars(
            select(ShotRow).where(ShotRow.manifest_id == row.id).order_by(ShotRow.sequence_number)
        ).all()
        return ShotManifest(
            id=UUID(row.id),
            project_id=UUID(row.project_id),
            version=row.version,
            script_hash=row.script_hash,
            channel_config_hash=row.channel_config_hash,
            character_registry_hash=row.character_registry_hash,
            planner_provider=row.planner_provider,
            planner_model=row.planner_model,
            editorial_rationale=row.editorial_rationale,
            shots=[Shot.model_validate(shot_row.payload) for shot_row in shot_rows],
            created_at=as_utc(row.created_at) or row.created_at,
            updated_at=as_utc(row.updated_at) or row.updated_at,
        )

    def latest_version(self, project_id: UUID) -> int:
        """Return the highest stored manifest version, or 0 when none exists."""
        value = self._session.scalar(
            select(func.max(ShotManifestRow.version)).where(
                ShotManifestRow.project_id == str(project_id)
            )
        )
        return int(value or 0)

    @staticmethod
    def _shot_row(manifest: ShotManifest, shot: Shot) -> ShotRow:
        return ShotRow(
            id=str(shot.uid),
            project_id=str(manifest.project_id),
            manifest_id=str(manifest.id),
            shot_id=shot.id,
            sequence_number=shot.sequence_number,
            asset_type=shot.asset_type.value,
            source_strategy=shot.source_strategy.value,
            visual_purpose=shot.visual_purpose.value,
            motion_strategy=shot.motion_strategy.value,
            qa_status=shot.qa_status.value,
            approval_status=shot.approval_status.value,
            requires_human_approval=shot.requires_human_approval,
            prompt_hash=shot.prompt.prompt_hash if shot.prompt else None,
            estimated_start_ms=shot.estimated_start_ms,
            estimated_end_ms=shot.estimated_end_ms,
            version=shot.version,
            payload=_dump(shot),
            created_at=shot.created_at,
            updated_at=shot.updated_at,
        )


class AssetRepository:
    """Stores generated and acquired assets."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, asset: Asset) -> None:
        """Insert or update an asset."""
        row = self._session.get(AssetRow, str(asset.id))
        if row is None:
            row = AssetRow(id=str(asset.id), created_at=asset.created_at)
            self._session.add(row)
        row.project_id = str(asset.project_id)
        row.shot_id = asset.shot_id
        row.version = asset.version
        row.asset_type = asset.asset_type.value
        row.status = asset.status.value
        row.approval_status = asset.approval_status.value
        row.provider = asset.provider
        row.model = asset.model
        row.prompt_hash = asset.prompt_hash
        row.checksum_sha256 = asset.checksum_sha256
        row.original_path = asset.original_path
        row.delivery_path = asset.delivery_path
        row.width = asset.width
        row.height = asset.height
        row.payload = _dump(asset)
        row.updated_at = asset.updated_at

    def get(self, asset_id: UUID) -> Asset | None:
        """Return one asset by id."""
        row = self._session.get(AssetRow, str(asset_id))
        return None if row is None else Asset.model_validate(row.payload)

    def list_for_project(self, project_id: UUID) -> list[Asset]:
        """Return every asset of a project, oldest first."""
        rows = self._session.scalars(
            select(AssetRow)
            .where(AssetRow.project_id == str(project_id))
            .order_by(AssetRow.shot_id, AssetRow.version)
        ).all()
        return [Asset.model_validate(row.payload) for row in rows]

    def list_for_shot(self, project_id: UUID, shot_id: str) -> list[Asset]:
        """Return every asset version for one shot, oldest first."""
        rows = self._session.scalars(
            select(AssetRow)
            .where(AssetRow.project_id == str(project_id), AssetRow.shot_id == shot_id)
            .order_by(AssetRow.version)
        ).all()
        return [Asset.model_validate(row.payload) for row in rows]

    def find_ready_by_prompt_hash(
        self, project_id: UUID, shot_id: str, prompt_hash: str
    ) -> Asset | None:
        """Return the newest READY asset matching a prompt hash — the idempotency lookup."""
        row = self._session.scalar(
            select(AssetRow)
            .where(
                AssetRow.project_id == str(project_id),
                AssetRow.shot_id == shot_id,
                AssetRow.prompt_hash == prompt_hash,
                AssetRow.status == AssetStatus.READY.value,
            )
            .order_by(AssetRow.version.desc())
            .limit(1)
        )
        return None if row is None else Asset.model_validate(row.payload)

    def max_version(self, project_id: UUID, shot_id: str) -> int:
        """Return the highest asset version for a shot, or 0 when none exists."""
        value = self._session.scalar(
            select(func.max(AssetRow.version)).where(
                AssetRow.project_id == str(project_id), AssetRow.shot_id == shot_id
            )
        )
        return int(value or 0)

    def checksum_owners(self, project_id: UUID, checksum: str) -> list[str]:
        """Return the shot ids of READY assets already holding ``checksum``."""
        rows = self._session.scalars(
            select(AssetRow.shot_id).where(
                AssetRow.project_id == str(project_id),
                AssetRow.checksum_sha256 == checksum,
                AssetRow.status == AssetStatus.READY.value,
            )
        ).all()
        return list(rows)


class JobRepository:
    """Stores provider job attempts."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, job: GenerationJob) -> None:
        """Insert or update a job."""
        row = self._session.get(GenerationJobRow, str(job.id))
        if row is None:
            row = GenerationJobRow(id=str(job.id), created_at=job.created_at)
            self._session.add(row)
        row.project_id = str(job.project_id)
        row.run_id = str(job.run_id)
        row.shot_id = job.shot_id
        row.stage = job.stage.value
        row.provider = job.provider
        row.model = job.model
        row.status = job.status.value
        row.request_id = job.request_id
        row.input_hash = job.input_hash
        row.output_hash = job.output_hash
        row.retry_count = job.retry_count
        row.asset_path = job.asset_path
        row.error_code = job.error_code
        row.error_message = job.error_message
        row.started_at = job.started_at
        row.completed_at = job.completed_at

    def count_for_run(self, run_id: UUID) -> int:
        """Return how many jobs belong to a run."""
        value = self._session.scalar(
            select(func.count())
            .select_from(GenerationJobRow)
            .where(GenerationJobRow.run_id == str(run_id))
        )
        return int(value or 0)


class QARepository:
    """Stores QA check outcomes."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def replace_for_project(self, project_id: UUID, results: list[QAResult]) -> None:
        """Replace all QA results for a project with a fresh set."""
        self._session.execute(delete(QAResultRow).where(QAResultRow.project_id == str(project_id)))
        for result in results:
            self._session.add(
                QAResultRow(
                    id=str(result.id),
                    project_id=str(result.project_id),
                    shot_id=result.shot_id,
                    asset_id=None if result.asset_id is None else str(result.asset_id),
                    check_name=result.check_name.value,
                    status=result.status.value,
                    severity=result.severity.value,
                    message=result.message,
                    details=dict(result.details),
                    checked_at=result.checked_at,
                )
            )

    def list_for_project(self, project_id: UUID) -> list[QAResult]:
        """Return every QA result for a project."""
        rows = self._session.scalars(
            select(QAResultRow)
            .where(QAResultRow.project_id == str(project_id))
            .order_by(QAResultRow.shot_id, QAResultRow.check_name)
        ).all()
        return [
            QAResult(
                id=UUID(row.id),
                project_id=UUID(row.project_id),
                shot_id=row.shot_id,
                asset_id=None if row.asset_id is None else UUID(row.asset_id),
                check_name=row.check_name,  # type: ignore[arg-type]  # validated by the enum
                status=row.status,  # type: ignore[arg-type]  # validated by the enum
                severity=row.severity,  # type: ignore[arg-type]  # validated by the enum
                message=row.message,
                details=dict(row.details),
                checked_at=as_utc(row.checked_at) or row.checked_at,
            )
            for row in rows
        ]


class ReviewRepository:
    """Stores human approval decisions."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def upsert(self, decision: ReviewDecision) -> None:
        """Insert or replace the decision for a shot."""
        existing = self._session.scalar(
            select(ReviewDecisionRow).where(
                ReviewDecisionRow.project_id == str(decision.project_id),
                ReviewDecisionRow.shot_id == decision.shot_id,
            )
        )
        if existing is not None:
            self._session.delete(existing)
            self._session.flush()
        self._session.add(
            ReviewDecisionRow(
                id=str(decision.id),
                project_id=str(decision.project_id),
                shot_id=decision.shot_id,
                asset_id=None if decision.asset_id is None else str(decision.asset_id),
                decision=decision.decision.value,
                comment=decision.comment,
                decided_by=decision.decided_by,
                decided_at=decision.decided_at,
            )
        )

    def list_for_project(self, project_id: UUID) -> list[ReviewDecision]:
        """Return every decision for a project."""
        rows = self._session.scalars(
            select(ReviewDecisionRow)
            .where(ReviewDecisionRow.project_id == str(project_id))
            .order_by(ReviewDecisionRow.shot_id)
        ).all()
        return [
            ReviewDecision(
                id=UUID(row.id),
                project_id=UUID(row.project_id),
                shot_id=row.shot_id,
                asset_id=None if row.asset_id is None else UUID(row.asset_id),
                decision=row.decision,  # type: ignore[arg-type]  # validated by the enum
                comment=row.comment,
                decided_by=row.decided_by,
                decided_at=as_utc(row.decided_at) or row.decided_at,
            )
            for row in rows
        ]


class UsageRepository:
    """Stores provider usage and cost."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: UsageRecord) -> None:
        """Insert a usage record."""
        self._session.add(
            UsageRecordRow(
                id=str(record.id),
                project_id=str(record.project_id),
                run_id=str(record.run_id),
                job_id=None if record.job_id is None else str(record.job_id),
                stage=record.stage.value,
                provider=record.provider,
                model=record.model,
                operation=record.operation,
                input_tokens=record.input_tokens,
                output_tokens=record.output_tokens,
                total_tokens=record.total_tokens,
                image_count=record.image_count,
                cost_usd=record.cost_usd,
                cost_is_known=record.cost_is_known,
                recorded_at=record.recorded_at,
            )
        )

    def known_cost_for_run(self, run_id: UUID) -> float:
        """Return the summed cost of calls whose cost is known. Unknown costs are excluded."""
        value = self._session.scalar(
            select(func.sum(UsageRecordRow.cost_usd)).where(
                UsageRecordRow.run_id == str(run_id),
                UsageRecordRow.cost_is_known.is_(True),
            )
        )
        return float(value or 0.0)

    def image_count_for_run(self, run_id: UUID) -> int:
        """Return how many images have been generated in a run so far."""
        value = self._session.scalar(
            select(func.sum(UsageRecordRow.image_count)).where(UsageRecordRow.run_id == str(run_id))
        )
        return int(value or 0)

    def has_unknown_cost(self, run_id: UUID) -> bool:
        """Return whether any call in the run reported an unknown cost."""
        value = self._session.scalar(
            select(func.count())
            .select_from(UsageRecordRow)
            .where(
                UsageRecordRow.run_id == str(run_id),
                UsageRecordRow.cost_is_known.is_(False),
            )
        )
        return bool(value)


class PipelineRunRepository:
    """Stores pipeline run records."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, run: PipelineRun) -> None:
        """Insert or update a run."""
        row = self._session.get(PipelineRunRow, str(run.id))
        if row is None:
            row = PipelineRunRow(id=str(run.id), started_at=run.started_at)
            self._session.add(row)
        row.project_id = str(run.project_id)
        row.stages = {"stages": [stage.value for stage in run.stages]}
        row.status = run.status.value
        row.entry_status = run.entry_status.value
        row.exit_status = None if run.exit_status is None else run.exit_status.value
        row.dry_run = run.dry_run
        row.forced = run.forced
        row.text_provider = run.text_provider
        row.image_provider = run.image_provider
        row.error_code = run.error_code
        row.error_message = run.error_message
        row.completed_at = run.completed_at

    def last_completed_at(self, project_id: UUID) -> datetime | None:
        """Return when the project last finished a run."""
        value = self._session.scalar(
            select(func.max(PipelineRunRow.completed_at)).where(
                PipelineRunRow.project_id == str(project_id)
            )
        )
        return as_utc(value)
