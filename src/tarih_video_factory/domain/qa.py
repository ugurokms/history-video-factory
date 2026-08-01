"""Quality-assurance records.

v0.1 implements *technical* QA only (file, format, dimensions, luminance, duplicates). Semantic
historical QA — "is this actually Martin Luther, in period-correct clothing?" — is deferred to a
future multimodal adapter behind the ``VisualQA`` port.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import QACheckName, QASeverity, QAStatus

__all__ = ["QAReport", "QAResult"]


class QAResult(DomainModel):
    """Outcome of a single QA check against a single asset."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    shot_id: str
    asset_id: UUID | None = None
    check_name: QACheckName
    status: QAStatus
    severity: QASeverity = QASeverity.INFO
    message: str = Field(description="Short, user-facing explanation.")
    details: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    checked_at: datetime = Field(default_factory=utc_now)

    @property
    def is_blocking(self) -> bool:
        """Return whether this result should block approval."""
        return self.status is QAStatus.FAIL


class QAReport(DomainModel):
    """Aggregated QA outcome for one project run."""

    project_id: UUID
    run_id: UUID
    results: list[QAResult] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=utc_now)

    @property
    def status(self) -> QAStatus:
        """Return the roll-up status across every result."""
        if not self.results:
            return QAStatus.SKIPPED
        if any(r.status is QAStatus.FAIL for r in self.results):
            return QAStatus.FAIL
        if any(r.status is QAStatus.WARN for r in self.results):
            return QAStatus.WARN
        if all(r.status is QAStatus.SKIPPED for r in self.results):
            return QAStatus.SKIPPED
        return QAStatus.PASS

    def status_for_shot(self, shot_id: str) -> QAStatus:
        """Return the roll-up status for one shot."""
        subset = [r for r in self.results if r.shot_id == shot_id]
        if not subset:
            return QAStatus.PENDING
        if any(r.status is QAStatus.FAIL for r in subset):
            return QAStatus.FAIL
        if any(r.status is QAStatus.WARN for r in subset):
            return QAStatus.WARN
        if all(r.status is QAStatus.SKIPPED for r in subset):
            return QAStatus.SKIPPED
        return QAStatus.PASS

    @property
    def failure_count(self) -> int:
        """Return the number of blocking failures."""
        return sum(1 for r in self.results if r.is_blocking)
