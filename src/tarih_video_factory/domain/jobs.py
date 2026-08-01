"""Provider jobs, usage accounting and pipeline runs.

These records are the state a durable workflow engine or an async job queue would need. They
exist now so that adding one later requires no domain change.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import JobStatus, PipelineStage, WorkflowStatus

__all__ = ["GenerationJob", "PipelineRun", "UsageRecord"]


class GenerationJob(DomainModel):
    """One attempt to obtain an artifact from a provider."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    run_id: UUID
    shot_id: str | None = None
    stage: PipelineStage
    provider: str
    model: str | None = None
    status: JobStatus = JobStatus.QUEUED
    request_id: str | None = None
    input_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    output_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    retry_count: int = Field(default=0, ge=0)
    asset_path: str | None = None
    error_code: str | None = None
    error_message: str | None = Field(
        default=None, description="Sanitised — never contains credentials."
    )
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_timing(self) -> GenerationJob:
        if (
            self.started_at is not None
            and self.completed_at is not None
            and self.completed_at < self.started_at
        ):
            raise ValueError("completed_at precedes started_at")
        if self.status is JobStatus.FAILED and not self.error_code:
            raise ValueError("failed jobs must record an error_code")
        return self

    @property
    def duration_ms(self) -> int | None:
        """Return the wall-clock duration, or ``None`` while the job is unfinished."""
        if self.started_at is None or self.completed_at is None:
            return None
        return int((self.completed_at - self.started_at).total_seconds() * 1000)


class UsageRecord(DomainModel):
    """Provider usage for one call.

    ``cost_usd`` is ``None`` when cost cannot be computed safely. A number is never invented.
    """

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    run_id: UUID
    job_id: UUID | None = None
    stage: PipelineStage
    provider: str
    model: str | None = None
    operation: str = Field(description="e.g. 'responses.create', 'images.generate'.")
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)
    image_count: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    cost_is_known: bool = False
    recorded_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_cost(self) -> UsageRecord:
        if self.cost_is_known and self.cost_usd is None:
            raise ValueError("cost_is_known=True requires a cost_usd value")
        if not self.cost_is_known and self.cost_usd is not None:
            raise ValueError("cost_usd must be None when the cost is not known")
        return self


class PipelineRun(DomainModel):
    """One CLI invocation that advanced the pipeline."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    stages: list[PipelineStage] = Field(default_factory=list)
    status: JobStatus = JobStatus.RUNNING
    entry_status: WorkflowStatus
    exit_status: WorkflowStatus | None = None
    dry_run: bool = False
    forced: bool = False
    text_provider: str | None = None
    image_provider: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None

    @property
    def duration_ms(self) -> int | None:
        """Return the wall-clock duration, or ``None`` while the run is in flight."""
        if self.completed_at is None:
            return None
        return int((self.completed_at - self.started_at).total_seconds() * 1000)
