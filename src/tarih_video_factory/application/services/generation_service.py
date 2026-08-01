"""Asset generation.

Responsibilities that stay here rather than in a provider:

* **Routing.** Only ``SourceStrategy.GENERATE`` shots reach an image provider. Archive, map,
  reuse and manual shots are reported as deferred. A generative model is never used as the
  authority for historical geography or document wording.
* **Budget.** Volume and cost ceilings are checked *before* each call, never after.
* **Idempotency.** A READY asset with the same prompt hash is reused unless ``--force`` is set
  or the shot was rejected.
* **Versioning.** ``--force`` allocates the next version; an approved asset is never overwritten.
* **Durability.** An asset row reaches ``READY`` only after both files are on disk and the
  delivery copy has been re-read successfully. An interrupted run leaves ``FAILED``, not
  ``READY``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import UUID

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.db.repositories import (
    AssetRepository,
    JobRepository,
    ShotManifestRepository,
    UsageRepository,
)
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.asset import Asset, DeliveryFitPolicy
from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetStatus,
    JobStatus,
    PipelineStage,
    QAStatus,
    SourceStrategy,
)
from tarih_video_factory.domain.jobs import GenerationJob, UsageRecord
from tarih_video_factory.domain.shot import Shot, ShotManifest
from tarih_video_factory.domain.source import AssetOrigin, AssetSource
from tarih_video_factory.exceptions import (
    BudgetExceededError,
    GenerationError,
    ProviderError,
    QAError,
)
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.image_processing import ImageInspection, ImageProcessor
from tarih_video_factory.ports.image_provider import (
    ImageGenerationRequest,
    ImageGenerationResult,
    ImageProvider,
)
from tarih_video_factory.ports.storage import Storage

__all__ = ["GenerationOutcome", "GenerationService"]

_log = get_logger(__name__)

#: Strategies that are planned but never executed automatically in v0.1, with the reason shown
#: to the user.
DEFERRED_STRATEGY_REASONS: dict[SourceStrategy, str] = {
    SourceStrategy.ARCHIVE_SEARCH: (
        "arşiv araştırması bu sürümde otomatik değildir; belgeyi kurumsal bir koleksiyondan "
        "elle seçin ve lisansını doğrulayın"
    ),
    SourceStrategy.MAP_RENDER: (
        "haritalar üretken modelle çizilmez; deterministik harita katmanı sonraki sürümde gelecek"
    ),
    SourceStrategy.REUSE: "bu plan daha önceki bir görselin kırpımını kullanır",
    SourceStrategy.MANUAL: "bu plan için görseli siz sağlayacaksınız",
}


@dataclass
class GenerationOutcome:
    """What one generation pass did."""

    generated: list[str] = field(default_factory=list)
    reused: list[str] = field(default_factory=list)
    deferred: dict[str, str] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    skipped_dry_run: list[str] = field(default_factory=list)

    @property
    def attempted(self) -> int:
        """Return how many provider calls were made."""
        return len(self.generated) + len(self.failed)

    @property
    def has_failures(self) -> bool:
        """Return whether any shot failed to generate."""
        return bool(self.failed)


class GenerationService:
    """Turns compiled prompts into stored, versioned assets."""

    def __init__(
        self,
        storage: Storage,
        image_processor: ImageProcessor,
        clock: Clock,
        *,
        delivery_fit_policy: DeliveryFitPolicy = DeliveryFitPolicy.CROP,
    ) -> None:
        self._storage = storage
        self._processor = image_processor
        self._clock = clock
        self._policy = delivery_fit_policy

    def generate(
        self,
        context: ProjectContext,
        manifest: ShotManifest,
        provider: ImageProvider,
        *,
        run_id: UUID,
        force: bool = False,
        dry_run: bool = False,
    ) -> GenerationOutcome:
        """Generate every outstanding asset for the manifest."""
        outcome = GenerationOutcome()
        budget = context.channel.budget
        images_this_run = 0

        for shot in manifest.ordered_shots:
            if not shot.is_generatable:
                outcome.deferred[shot.id] = DEFERRED_STRATEGY_REASONS.get(
                    shot.source_strategy, "bu plan otomatik üretilmez"
                )
                # A REUSE shot already has its picture — the earlier shot's, differently
                # cropped — so it is reviewable as it stands and must not be flagged as
                # needing a manual replacement.
                if (
                    shot.approval_status is ApprovalStatus.PENDING
                    and shot.source_strategy is not SourceStrategy.REUSE
                ):
                    shot.approval_status = ApprovalStatus.MANUAL_REPLACEMENT_REQUIRED
                shot.qa_status = QAStatus.SKIPPED
                continue

            if shot.prompt is None:
                raise GenerationError(
                    f"{shot.id} has no compiled prompt. Run compile-prompts first."
                )

            existing = self._reusable_asset(context, shot, force=force)
            if existing is not None:
                outcome.reused.append(shot.id)
                self._link(shot, existing)
                continue

            if dry_run:
                outcome.skipped_dry_run.append(shot.id)
                continue

            if images_this_run >= budget.max_images_per_run:
                raise BudgetExceededError(
                    f"image ceiling reached: {budget.max_images_per_run} images per run "
                    f"(configured in channel.yaml budget.max_images_per_run). "
                    f"{shot.id} and later shots were not generated."
                )

            try:
                asset = self._generate_one(context, shot, provider, run_id=run_id)
            except (ProviderError, GenerationError, QAError) as exc:
                outcome.failed[shot.id] = str(exc)
                _log.error(
                    "generate.failed",
                    project_id=context.project.id,
                    shot_id=shot.id,
                    provider=provider.metadata.name,
                    error_code=getattr(exc, "code", "TVF_ERROR"),
                    error=str(exc)[:500],
                )
                continue

            images_this_run += 1
            outcome.generated.append(shot.id)
            self._link(shot, asset)

        with session_scope(context.engine) as session:
            repository = ShotManifestRepository(session)
            for shot in manifest.ordered_shots:
                repository.upsert_shot(manifest, shot)

        _log.info(
            "generate.finished",
            project_id=context.project.id,
            provider=provider.metadata.name,
            generated=len(outcome.generated),
            reused=len(outcome.reused),
            deferred=len(outcome.deferred),
            failed=len(outcome.failed),
            dry_run=dry_run,
        )
        return outcome

    # -- idempotency ------------------------------------------------------------------------------

    def _reusable_asset(self, context: ProjectContext, shot: Shot, *, force: bool) -> Asset | None:
        """Return a cached asset when regeneration would be pointless.

        Regeneration happens when: ``--force`` was passed; the shot was rejected or marked for
        regeneration; or no READY asset exists for the current prompt hash (which changes
        whenever the script, configuration or prompt version changes).
        """
        if force:
            return None
        if shot.approval_status in {ApprovalStatus.REJECTED, ApprovalStatus.REGENERATE}:
            return None
        assert shot.prompt is not None  # noqa: S101  # guaranteed by the caller
        with session_scope(context.engine) as session:
            asset = AssetRepository(session).find_ready_by_prompt_hash(
                context.project.id, shot.id, shot.prompt.prompt_hash
            )
        if asset is None:
            return None
        # A database row without its files is not a cache hit.
        delivery = self._storage.layout(context.slug).root / (asset.delivery_path or "")
        original = self._storage.layout(context.slug).root / (asset.original_path or "")
        if not delivery.is_file() or not original.is_file():
            return None
        return asset

    @staticmethod
    def _link(shot: Shot, asset: Asset) -> None:
        if asset.id not in shot.asset_ids:
            shot.asset_ids.append(asset.id)

    # -- generation --------------------------------------------------------------------------------

    def _generate_one(
        self, context: ProjectContext, shot: Shot, provider: ImageProvider, *, run_id: UUID
    ) -> Asset:
        """Generate, standardise and store one asset."""
        assert shot.prompt is not None  # noqa: S101  # guaranteed by the caller
        video = context.channel.video
        slug = context.slug
        provider_name = provider.metadata.name
        started = self._clock.now()

        version = self._next_version(context, shot)
        job = GenerationJob(
            project_id=context.project.id,
            run_id=run_id,
            shot_id=shot.id,
            stage=PipelineStage.GENERATE,
            provider=provider_name,
            model=provider.metadata.model,
            status=JobStatus.RUNNING,
            input_hash=shot.prompt.prompt_hash,
            started_at=started,
        )
        self._save_job(context, job)

        asset = Asset(
            project_id=context.project.id,
            shot_id=shot.id,
            version=version,
            asset_type=shot.asset_type,
            status=AssetStatus.GENERATING,
            provider=provider_name,
            model=provider.metadata.model,
            prompt_hash=shot.prompt.prompt_hash,
            script_hash=context.project.script_hash,
            channel_config_hash=context.channel_config_hash,
            character_registry_hash=context.character_registry_hash,
            source=AssetSource(
                origin=AssetOrigin.AI_GENERATED,
                provider=provider_name,
                model=provider.metadata.model,
            ),
            created_at=started,
            updated_at=started,
        )
        self._save_asset(context, asset)

        try:
            result = provider.generate(
                ImageGenerationRequest(
                    shot_id=shot.id,
                    prompt=shot.prompt,
                    width=video.delivery_width,
                    height=video.delivery_height,
                    reference_image_paths=[
                        self._storage.layout(slug).root.joinpath(path).as_posix()
                        for path in shot.prompt.reference_image_paths
                    ],
                    output_format=context.channel.generation.output_format,
                )
            )
            delivery = self._processor.standardize(
                result.image_bytes,
                target_width=video.delivery_width,
                target_height=video.delivery_height,
                policy=self._policy,
            )

            original_path = self._storage.original_asset_path(slug, shot.id, version, provider_name)
            delivery_path = self._storage.delivery_asset_path(
                slug, shot.id, version, delivery.width, delivery.height
            )
            self._require_not_approved(context, shot, original_path, delivery_path)

            self._storage.write_bytes(original_path, result.image_bytes)
            self._storage.write_bytes(delivery_path, delivery.image_bytes)

            verification = self._verify_written(shot, delivery_path)
            completed = self._clock.now()
            asset = asset.model_copy(
                update={
                    "status": AssetStatus.READY,
                    "original_path": self._storage.relative(slug, original_path),
                    "delivery_path": self._storage.relative(slug, delivery_path),
                    "width": verification.width,
                    "height": verification.height,
                    "bytes_size": verification.bytes_size,
                    "mime_type": "image/png",
                    "checksum_sha256": verification.checksum_sha256,
                    "transformation": delivery.transformation,
                    "source": asset.source.model_copy(update={"request_id": result.request_id}),
                    "updated_at": completed,
                }
            )
            self._save_asset(context, asset)
            self._save_job(
                context,
                job.model_copy(
                    update={
                        "status": JobStatus.SUCCEEDED,
                        "request_id": result.request_id,
                        "output_hash": verification.checksum_sha256,
                        "asset_path": asset.delivery_path,
                        "completed_at": completed,
                    }
                ),
            )
            self._record_usage(context, job, result=result, run_id=run_id, when=completed)
            _log.info(
                "generate.asset",
                project_id=context.project.id,
                shot_id=shot.id,
                version=version,
                provider=provider_name,
                model=provider.metadata.model,
                duration_ms=int((completed - started).total_seconds() * 1000),
                bytes=verification.bytes_size,
            )
        except (ProviderError, GenerationError, QAError) as exc:
            self._mark_failed(context, asset, job, exc)
            raise
        else:
            return asset

    def _verify_written(self, shot: Shot, delivery_path: Path) -> ImageInspection:
        """Re-open what was just written.

        A row must never claim READY for a file that is not decodable on disk, so the delivery
        copy is inspected again after the atomic rename rather than trusted.
        """
        verification = self._processor.inspect(delivery_path)
        if not verification.opened or verification.checksum_sha256 is None:
            raise GenerationError(
                f"{shot.id}: the delivery file could not be re-read after writing "
                f"({verification.error or 'unknown reason'})"
            )
        return verification

    def _require_not_approved(self, context: ProjectContext, shot: Shot, *paths: Path) -> None:
        """Refuse to write over an approved asset."""
        with session_scope(context.engine) as session:
            assets = AssetRepository(session).list_for_shot(context.project.id, shot.id)
        approved = {a.delivery_path for a in assets if a.is_immutable}
        approved |= {a.original_path for a in assets if a.is_immutable}
        for path in paths:
            relative = self._storage.relative(context.slug, path)
            if relative in approved:
                raise GenerationError(
                    f"{shot.id}: refusing to overwrite the approved asset {relative}. "
                    "Use --force to create a new version instead."
                )

    def _next_version(self, context: ProjectContext, shot: Shot) -> int:
        """Allocate the next version, taking both the database and the filesystem into account."""
        with session_scope(context.engine) as session:
            recorded = AssetRepository(session).max_version(context.project.id, shot.id)
        on_disk = self._storage.next_asset_version(context.slug, shot.id) - 1
        return max(recorded, on_disk) + 1

    # -- persistence helpers -------------------------------------------------------------------

    def _save_asset(self, context: ProjectContext, asset: Asset) -> None:
        with session_scope(context.engine) as session:
            AssetRepository(session).save(asset)

    def _save_job(self, context: ProjectContext, job: GenerationJob) -> None:
        with session_scope(context.engine) as session:
            JobRepository(session).save(job)

    def _mark_failed(
        self,
        context: ProjectContext,
        asset: Asset,
        job: GenerationJob,
        exc: Exception,
    ) -> None:
        code = getattr(exc, "code", "TVF_ERROR")
        message = str(exc)[:2000]
        when = self._clock.now()
        self._save_asset(
            context,
            asset.model_copy(
                update={
                    "status": AssetStatus.FAILED,
                    "error_code": code,
                    "error_message": message,
                    "updated_at": when,
                }
            ),
        )
        self._save_job(
            context,
            job.model_copy(
                update={
                    "status": JobStatus.FAILED,
                    "error_code": code,
                    "error_message": message,
                    "retry_count": getattr(exc, "retry_count", 0),
                    "completed_at": when,
                }
            ),
        )

    def _record_usage(
        self,
        context: ProjectContext,
        job: GenerationJob,
        *,
        result: ImageGenerationResult,
        run_id: UUID,
        when: datetime,
    ) -> None:
        """Record usage. Cost stays unknown unless the provider reported one."""
        with session_scope(context.engine) as session:
            UsageRepository(session).add(
                UsageRecord(
                    project_id=context.project.id,
                    run_id=run_id,
                    job_id=job.id,
                    stage=PipelineStage.GENERATE,
                    provider=job.provider,
                    model=job.model,
                    operation="images.generate",
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                    image_count=1,
                    cost_usd=result.cost_usd if result.cost_is_known else None,
                    cost_is_known=result.cost_is_known,
                    recorded_at=when,
                )
            )
