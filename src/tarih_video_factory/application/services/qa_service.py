"""Technical quality assurance.

Ten deterministic checks per delivery asset. This layer answers *technical* questions only —
whether the file decodes, has the right dimensions, is not blank and is not a duplicate.

It deliberately does **not** guess at historical correctness. "Is this actually Martin Luther,
in period-correct clothing, without anachronisms?" needs a multimodal model and is reserved for
the ``VisualQA`` port. Approximating it with pixel heuristics would produce confident nonsense.
"""

from __future__ import annotations

from collections import defaultdict
from uuid import UUID

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.db.repositories import AssetRepository, QARepository
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.asset import Asset
from tarih_video_factory.domain.enums import (
    AssetStatus,
    QACheckName,
    QASeverity,
    QAStatus,
    SourceStrategy,
)
from tarih_video_factory.domain.qa import QAReport, QAResult
from tarih_video_factory.domain.shot import Shot, ShotManifest
from tarih_video_factory.exporters.manifest_exporter import render_qa_report
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.image_processing import ImageInspection, ImageProcessor
from tarih_video_factory.ports.storage import Storage

__all__ = [
    "ASPECT_RATIO_TOLERANCE",
    "BLACK_LUMINANCE_THRESHOLD",
    "BLANK_STDDEV_THRESHOLD",
    "QAService",
]

_log = get_logger(__name__)

#: Delivery aspect ratio must match the configured one to within this fraction.
ASPECT_RATIO_TOLERANCE = 0.01

#: Mean luminance at or below this is treated as an entirely black frame.
BLACK_LUMINANCE_THRESHOLD = 1.0

#: Luminance standard deviation below this means a flat, featureless frame.
BLANK_STDDEV_THRESHOLD = 1.5


class QAService:
    """Runs technical checks over every delivery asset and rolls the results up per shot."""

    def __init__(self, storage: Storage, image_processor: ImageProcessor, clock: Clock) -> None:
        self._storage = storage
        self._processor = image_processor
        self._clock = clock

    def run(self, context: ProjectContext, manifest: ShotManifest, *, run_id: UUID) -> QAReport:
        """Check every READY asset and update each shot's ``qa_status``."""
        with session_scope(context.engine) as session:
            assets = AssetRepository(session).list_for_project(context.project.id)

        latest = self._latest_ready_per_shot(assets)
        checksum_owners: dict[str, list[str]] = defaultdict(list)
        results: list[QAResult] = []

        for shot in manifest.ordered_shots:
            asset = latest.get(shot.id)
            if asset is None:
                results.append(self._skipped(context, shot))
                shot.qa_status = QAStatus.SKIPPED
                continue

            path = self._storage.layout(context.slug).root / (asset.delivery_path or "")
            inspection = self._processor.inspect(path)
            shot_results = self._check(context, shot, asset, inspection, checksum_owners)
            results.extend(shot_results)
            shot.qa_status = _roll_up(shot_results)

        report = QAReport(
            project_id=context.project.id,
            run_id=run_id,
            results=results,
            generated_at=self._clock.now(),
        )
        with session_scope(context.engine) as session:
            QARepository(session).replace_for_project(context.project.id, results)
        self._storage.write_text(
            context.layout.exports_dir / "qa_report.json", render_qa_report(report)
        )

        _log.info(
            "qa.finished",
            project_id=context.project.id,
            checks=len(results),
            failures=report.failure_count,
            status=report.status.value,
        )
        return report

    def load(self, context: ProjectContext) -> list[QAResult]:
        """Return the stored QA results."""
        with session_scope(context.engine) as session:
            return QARepository(session).list_for_project(context.project.id)

    # -- checks ------------------------------------------------------------------------------------

    @staticmethod
    def _latest_ready_per_shot(assets: list[Asset]) -> dict[str, Asset]:
        latest: dict[str, Asset] = {}
        for asset in assets:
            if asset.status is not AssetStatus.READY:
                continue
            current = latest.get(asset.shot_id)
            if current is None or asset.version > current.version:
                latest[asset.shot_id] = asset
        return latest

    def _skipped(self, context: ProjectContext, shot: Shot) -> QAResult:
        reason = (
            "bu plan otomatik üretilmediği için teknik QA uygulanmadı"
            if shot.source_strategy is not SourceStrategy.GENERATE
            else "bu plan için hazır bir görsel yok"
        )
        return QAResult(
            project_id=context.project.id,
            shot_id=shot.id,
            check_name=QACheckName.FILE_EXISTS,
            status=QAStatus.SKIPPED,
            severity=QASeverity.INFO,
            message=reason,
            details={"source_strategy": shot.source_strategy.value},
            checked_at=self._clock.now(),
        )

    def _check(
        self,
        context: ProjectContext,
        shot: Shot,
        asset: Asset,
        inspection: ImageInspection,
        checksum_owners: dict[str, list[str]],
    ) -> list[QAResult]:
        """Run every technical check for one asset."""
        video = context.channel.video
        now = self._clock.now()
        results: list[QAResult] = []

        def add(
            check: QACheckName,
            passed: bool,
            message: str,
            *,
            severity: QASeverity = QASeverity.ERROR,
            details: dict[str, str | int | float | bool | None] | None = None,
        ) -> None:
            results.append(
                QAResult(
                    project_id=context.project.id,
                    shot_id=shot.id,
                    asset_id=asset.id,
                    check_name=check,
                    status=QAStatus.PASS
                    if passed
                    else (QAStatus.WARN if severity is QASeverity.WARNING else QAStatus.FAIL),
                    severity=QASeverity.INFO if passed else severity,
                    message=message,
                    details=details or {},
                    checked_at=now,
                )
            )

        add(
            QACheckName.FILE_EXISTS,
            inspection.exists,
            "dosya mevcut" if inspection.exists else f"dosya bulunamadı: {asset.delivery_path}",
            details={"path": asset.delivery_path},
        )
        add(
            QACheckName.FILE_OPENS,
            inspection.opened,
            "dosya açıldı" if inspection.opened else f"dosya açılamadı: {inspection.error}",
        )

        if not inspection.opened:
            # Every remaining check needs decoded pixels; reporting them as failures too would
            # bury the single real problem under nine derived ones.
            return results

        expected_format = context.channel.generation.output_format.upper()
        actual_format = (inspection.image_format or "").upper()
        add(
            QACheckName.VALID_FORMAT,
            actual_format == expected_format,
            f"biçim {actual_format or 'bilinmiyor'} (beklenen {expected_format})",
            details={"format": inspection.image_format},
        )
        add(
            QACheckName.NON_ZERO_DIMENSIONS,
            bool(inspection.width and inspection.height),
            f"boyut {inspection.width}x{inspection.height}",
            details={"width": inspection.width, "height": inspection.height},
        )

        ratio = inspection.aspect_ratio
        expected_ratio = video.aspect_ratio_value
        ratio_ok = ratio is not None and abs(ratio - expected_ratio) <= ASPECT_RATIO_TOLERANCE
        add(
            QACheckName.ASPECT_RATIO,
            ratio_ok,
            f"en/boy oranı {ratio:.4f} (beklenen {expected_ratio:.4f})"
            if ratio is not None
            else "en/boy oranı hesaplanamadı",
            details={"ratio": ratio, "expected": expected_ratio},
        )

        resolution_ok = (
            inspection.width == video.delivery_width and inspection.height == video.delivery_height
        )
        add(
            QACheckName.DELIVERY_RESOLUTION,
            resolution_ok,
            f"çözünürlük {inspection.width}x{inspection.height} "
            f"(beklenen {video.delivery_width}x{video.delivery_height})",
            details={"width": inspection.width, "height": inspection.height},
        )

        mean = inspection.mean_luminance
        add(
            QACheckName.NOT_ALL_BLACK,
            mean is not None and mean > BLACK_LUMINANCE_THRESHOLD,
            f"ortalama parlaklık {mean:.2f}" if mean is not None else "parlaklık ölçülemedi",
            details={"mean_luminance": mean},
        )

        stddev = inspection.luminance_stddev
        add(
            QACheckName.NOT_BLANK,
            stddev is not None and stddev > BLANK_STDDEV_THRESHOLD,
            f"parlaklık sapması {stddev:.2f}" if stddev is not None else "sapma ölçülemedi",
            severity=QASeverity.WARNING,
            details={"luminance_stddev": stddev},
        )

        checksum = inspection.checksum_sha256
        add(
            QACheckName.CHECKSUM_AVAILABLE,
            checksum is not None,
            f"sha256 {checksum[:16]}…" if checksum else "sağlama toplamı hesaplanamadı",
            details={"checksum_sha256": checksum},
        )

        duplicates = checksum_owners.get(checksum or "", [])
        add(
            QACheckName.NO_DUPLICATE_CHECKSUM,
            not duplicates,
            "benzersiz görsel"
            if not duplicates
            else f"aynı görsel şu planlarda da var: {', '.join(duplicates)}",
            severity=QASeverity.WARNING,
            details={"duplicate_of": ", ".join(duplicates) or None},
        )
        if checksum:
            checksum_owners[checksum].append(shot.id)

        return results


def _roll_up(results: list[QAResult]) -> QAStatus:
    """Reduce a shot's check results to a single status."""
    if not results:
        return QAStatus.PENDING
    if any(r.status is QAStatus.FAIL for r in results):
        return QAStatus.FAIL
    if any(r.status is QAStatus.WARN for r in results):
        return QAStatus.WARN
    if all(r.status is QAStatus.SKIPPED for r in results):
        return QAStatus.SKIPPED
    return QAStatus.PASS
