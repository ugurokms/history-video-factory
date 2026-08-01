"""Pipeline orchestration.

Owns stage ordering, run identity, state transitions and failure recording. Every stage is a
plain synchronous call that takes a project and returns a typed result, which is what would let
a job queue or a durable workflow engine wrap them later without touching the domain.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

from tarih_video_factory.application.container import Container, ProviderChoice
from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.application.services.export_service import ExportResult, ExportService
from tarih_video_factory.application.services.generation_service import (
    GenerationOutcome,
    GenerationService,
)
from tarih_video_factory.application.services.project_service import ProjectService
from tarih_video_factory.application.services.prompt_compilation_service import (
    PromptCompilationService,
)
from tarih_video_factory.application.services.qa_service import QAService
from tarih_video_factory.application.services.review_service import (
    ImportedDecisions,
    ReviewService,
)
from tarih_video_factory.application.services.script_ingest_service import ScriptIngestService
from tarih_video_factory.application.services.shot_planning_service import ShotPlanningService
from tarih_video_factory.db.repositories import AssetRepository, PipelineRunRepository
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.enums import (
    AssetStatus,
    JobStatus,
    PipelineStage,
    QAStatus,
    WorkflowStatus,
)
from tarih_video_factory.domain.jobs import PipelineRun
from tarih_video_factory.domain.qa import QAReport
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import ShotManifest
from tarih_video_factory.exceptions import TarihVideoFactoryError, ValidationError
from tarih_video_factory.logging import bind_stage, get_logger, run_context
from tarih_video_factory.ports.image_provider import ImageProviderCapabilities

__all__ = ["BuildReport", "Pipeline", "ProjectStatusReport"]

_log = get_logger(__name__)


@dataclass
class BuildReport:
    """What a full ``build`` produced."""

    run_id: UUID
    slug: str
    shot_count: int = 0
    total_duration_ms: int = 0
    generation: GenerationOutcome = field(default_factory=GenerationOutcome)
    qa_status: QAStatus = QAStatus.PENDING
    qa_failures: int = 0
    review_path: str = ""
    decisions_path: str = ""
    export: ExportResult | None = None
    dry_run: bool = False


@dataclass(frozen=True)
class ProjectStatusReport:
    """A snapshot of a project for the ``status`` command."""

    slug: str
    title: str
    status: WorkflowStatus
    manifest_version: int
    shot_count: int
    generatable_count: int
    ready_assets: int
    qa_status: QAStatus
    approvals: dict[str, int]
    total_duration_ms: int
    last_error_code: str | None
    last_error_message: str | None


class Pipeline:
    """Runs pipeline stages in order and keeps project state consistent."""

    def __init__(self, container: Container) -> None:
        self._container = container
        self._settings = container.settings
        self.projects = ProjectService(container.settings, container.storage, container.clock)
        self.ingest_service = ScriptIngestService(container.storage, container.clock)
        self.planning = ShotPlanningService(container.storage)
        self.prompts = PromptCompilationService()
        self.generation = GenerationService(
            container.storage, container.image_processor, container.clock
        )
        self.qa = QAService(container.storage, container.image_processor, container.clock)
        self.review = ReviewService(
            container.storage,
            container.image_processor,
            container.clock,
            container.review_renderer,
        )
        self.exports = ExportService(container.storage, container.clock, container.review_renderer)

    # -- stages --------------------------------------------------------------------------------

    def init_project(
        self, slug: str, *, title: str | None = None, exist_ok: bool = False
    ) -> ProjectContext:
        """Create a project, seeding configuration from a matching example when one exists."""
        example = slug if (self._settings.examples_root / slug).is_dir() else None
        return self.projects.create(slug, title=title, example=example, exist_ok=exist_ok)

    def ingest(self, context: ProjectContext, script_path: Path) -> ScriptDocument:
        """Ingest a script and advance the project to ``INGESTED``."""
        with bind_stage(PipelineStage.INGEST.value, project_id=str(context.project.id)):
            document = self.ingest_service.ingest(context, script_path)
            project = context.project.model_copy(update={"script_hash": document.script_hash})
            context = self.projects.save(context, project)
            self.projects.transition(context, WorkflowStatus.INGESTED)
        return document

    def plan(
        self,
        context: ProjectContext,
        *,
        text_provider: ProviderChoice,
        force: bool = False,
    ) -> tuple[ProjectContext, ShotManifest]:
        """Plan shots and advance the project to ``PLAN_READY``."""
        document = self.ingest_service.load(context)
        if document is None:
            raise ValidationError(
                f"project {context.slug} has no ingested script. Run: "
                f"tarih-video-factory ingest {context.slug} --script <path>"
            )

        existing = self.planning.load(context)
        if (
            existing is not None
            and not force
            and existing.script_hash == document.script_hash
            and existing.channel_config_hash == context.channel_config_hash
            and existing.character_registry_hash == context.character_registry_hash
            and existing.planner_provider == text_provider.value
        ):
            _log.info("plan.cached", project_id=context.project.id, version=existing.version)
            return context, existing

        with bind_stage(PipelineStage.PLAN.value, project_id=str(context.project.id)):
            context = self.projects.transition(context, WorkflowStatus.PLANNING)
            planner = self._container.text_planner(text_provider)
            version = self.planning.latest_version(context) + 1
            result = self.planning.plan(context, document, planner, manifest_version=version)
            project = context.project.model_copy(update={"manifest_version": version})
            context = self.projects.save(context, project)
            context = self.projects.transition(context, WorkflowStatus.PLAN_READY)
        return context, result.manifest

    def compile_prompts(
        self,
        context: ProjectContext,
        manifest: ShotManifest,
        *,
        image_provider: ProviderChoice,
    ) -> ShotManifest:
        """Compile prompts for every generatable shot."""
        with bind_stage(PipelineStage.COMPILE_PROMPTS.value, project_id=str(context.project.id)):
            capabilities = self._capabilities(image_provider)
            manifest = self.prompts.compile_manifest(
                context,
                manifest,
                capabilities=capabilities,
                target_provider=image_provider.value,
            )
            self.planning.save(context, manifest)
        return manifest

    def generate(
        self,
        context: ProjectContext,
        manifest: ShotManifest,
        *,
        image_provider: ProviderChoice,
        run_id: UUID,
        force: bool = False,
        dry_run: bool = False,
    ) -> tuple[ProjectContext, GenerationOutcome]:
        """Generate outstanding assets and advance the project to ``QA_PENDING``."""
        with bind_stage(PipelineStage.GENERATE.value, project_id=str(context.project.id)):
            context = self.projects.transition(context, WorkflowStatus.GENERATING)
            provider = self._container.image_provider(image_provider)
            outcome = self.generation.generate(
                context, manifest, provider, run_id=run_id, force=force, dry_run=dry_run
            )
            self.planning.save(context, manifest)
            context = self.projects.transition(context, WorkflowStatus.QA_PENDING)
        return context, outcome

    def run_qa(
        self, context: ProjectContext, manifest: ShotManifest, *, run_id: UUID
    ) -> tuple[ProjectContext, QAReport]:
        """Run technical QA and advance the project to ``HUMAN_REVIEW``."""
        with bind_stage(PipelineStage.QA.value, project_id=str(context.project.id)):
            report = self.qa.run(context, manifest, run_id=run_id)
            self.planning.save(context, manifest)
            context = self.projects.transition(context, WorkflowStatus.HUMAN_REVIEW)
        return context, report

    def render_review(
        self, context: ProjectContext, manifest: ShotManifest, *, image_provider: ProviderChoice
    ) -> tuple[str, str]:
        """Render the Turkish review page and the decisions template."""
        with bind_stage(PipelineStage.REVIEW.value, project_id=str(context.project.id)):
            return self.review.render(
                context,
                manifest,
                self.qa.load(context),
                image_provider=image_provider.value,
            )

    def import_decisions(
        self, context: ProjectContext, manifest: ShotManifest, decisions_path: Path
    ) -> ImportedDecisions:
        """Import and validate hand-edited review decisions."""
        with bind_stage(PipelineStage.IMPORT_DECISIONS.value, project_id=str(context.project.id)):
            return self.review.import_decisions(context, manifest, decisions_path)

    def export(self, context: ProjectContext, manifest: ShotManifest) -> ExportResult:
        """Write the manifest, CSV and edit plan, then advance to ``EXPORTED``."""
        with bind_stage(PipelineStage.EXPORT.value, project_id=str(context.project.id)):
            result = self.exports.export(context, manifest)
            if context.project.status is not WorkflowStatus.APPROVED:
                context = self.projects.transition(context, WorkflowStatus.APPROVED)
            self.projects.transition(context, WorkflowStatus.EXPORTED)
        return result

    # -- orchestration --------------------------------------------------------------------------

    def build(
        self,
        slug: str,
        *,
        text_provider: ProviderChoice = ProviderChoice.MOCK,
        image_provider: ProviderChoice = ProviderChoice.MOCK,
        script_path: Path | None = None,
        force: bool = False,
        dry_run: bool = False,
    ) -> BuildReport:
        """Run the whole vertical slice for one project.

        A missing project is initialised from a matching example when one exists, so that the
        documented demonstration command works from a clean checkout.
        """
        run_id = uuid4()
        context = self._prepare(slug, script_path)
        report = BuildReport(run_id=run_id, slug=slug, dry_run=dry_run)

        with run_context(run_id=str(run_id), project_id=str(context.project.id), slug=slug):
            run = PipelineRun(
                id=run_id,
                project_id=context.project.id,
                stages=[],
                status=JobStatus.RUNNING,
                entry_status=context.project.status,
                dry_run=dry_run,
                forced=force,
                text_provider=text_provider.value,
                image_provider=image_provider.value,
                started_at=self._container.clock.now(),
            )
            self._save_run(context, run)

            try:
                context, manifest = self.plan(context, text_provider=text_provider, force=force)
                report.shot_count = len(manifest.shots)
                report.total_duration_ms = manifest.total_estimated_duration_ms

                manifest = self.compile_prompts(context, manifest, image_provider=image_provider)
                context, report.generation = self.generate(
                    context,
                    manifest,
                    image_provider=image_provider,
                    run_id=run_id,
                    force=force,
                    dry_run=dry_run,
                )
                context, qa_report = self.run_qa(context, manifest, run_id=run_id)
                report.qa_status = qa_report.status
                report.qa_failures = qa_report.failure_count

                report.review_path, report.decisions_path = self.render_review(
                    context, manifest, image_provider=image_provider
                )
                report.export = self.export(context, manifest)

                run = run.model_copy(
                    update={
                        "status": JobStatus.SUCCEEDED,
                        "stages": list(PipelineStage),
                        "exit_status": WorkflowStatus.EXPORTED,
                        "completed_at": self._container.clock.now(),
                    }
                )
                self._save_run(context, run)
            except TarihVideoFactoryError as exc:
                self._record_failure(context, run, exc)
                raise

        return report

    def status(self, slug: str) -> ProjectStatusReport:
        """Return a snapshot of a project without changing anything."""
        context = self.projects.open(slug)
        manifest = self.planning.load(context)
        shots = manifest.ordered_shots if manifest else []

        approvals: dict[str, int] = {}
        for shot in shots:
            approvals[shot.approval_status.value] = approvals.get(shot.approval_status.value, 0) + 1

        qa_results = self.qa.load(context)
        qa_status = QAStatus.PENDING
        if qa_results:
            if any(r.status is QAStatus.FAIL for r in qa_results):
                qa_status = QAStatus.FAIL
            elif any(r.status is QAStatus.WARN for r in qa_results):
                qa_status = QAStatus.WARN
            else:
                qa_status = QAStatus.PASS

        with session_scope(context.engine) as session:
            assets = AssetRepository(session).list_for_project(context.project.id)

        return ProjectStatusReport(
            slug=context.slug,
            title=context.project.title,
            status=context.project.status,
            manifest_version=manifest.version if manifest else 0,
            shot_count=len(shots),
            generatable_count=sum(1 for shot in shots if shot.is_generatable),
            ready_assets=sum(1 for asset in assets if asset.status is AssetStatus.READY),
            qa_status=qa_status,
            approvals=approvals,
            total_duration_ms=manifest.total_estimated_duration_ms if manifest else 0,
            last_error_code=context.project.last_error_code,
            last_error_message=context.project.last_error_message,
        )

    # -- internals -------------------------------------------------------------------------------

    def _prepare(self, slug: str, script_path: Path | None) -> ProjectContext:
        """Open the project, creating and ingesting from an example when necessary."""
        example_dir = self._settings.examples_root / slug
        if not self.projects.exists(slug):
            if script_path is None and not example_dir.is_dir():
                raise ValidationError(
                    f"project {slug!r} does not exist and there is no examples/{slug} to seed "
                    f"it from. Run: tarih-video-factory init {slug}"
                )
            self.init_project(slug, exist_ok=True)

        context = self.projects.open(slug)
        if self.ingest_service.load(context) is None or script_path is not None:
            resolved = script_path or self._example_script(example_dir)
            if resolved is None:
                raise ValidationError(
                    f"project {slug!r} has no ingested script. Run: "
                    f"tarih-video-factory ingest {slug} --script <path>"
                )
            self.ingest(context, resolved)
            context = self.projects.open(slug)
        return context

    @staticmethod
    def _example_script(example_dir: Path) -> Path | None:
        input_dir = example_dir / "input"
        if not input_dir.is_dir():
            return None
        candidates = sorted([p for p in input_dir.iterdir() if p.suffix.lower() in {".md", ".txt"}])
        return candidates[0] if candidates else None

    def _capabilities(self, image_provider: ProviderChoice) -> ImageProviderCapabilities:
        """Resolve provider capabilities without requiring credentials.

        Compiling prompts must work offline, so a misconfigured real provider falls back to the
        conservative capability set rather than blocking the stage.
        """
        try:
            return self._container.image_provider(image_provider).capabilities
        except TarihVideoFactoryError:
            return ImageProviderCapabilities()

    def _save_run(self, context: ProjectContext, run: PipelineRun) -> None:
        with session_scope(context.engine) as session:
            PipelineRunRepository(session).save(run)

    def _record_failure(
        self, context: ProjectContext, run: PipelineRun, exc: TarihVideoFactoryError
    ) -> None:
        self._save_run(
            context,
            run.model_copy(
                update={
                    "status": JobStatus.FAILED,
                    "error_code": exc.code,
                    "error_message": str(exc)[:2000],
                    "completed_at": self._container.clock.now(),
                }
            ),
        )
        self.projects.record_failure(context, code=exc.code, message=str(exc))
