"""SQLAlchemy ORM models — the state of record for a project.

Portable JSON artifacts (``shot_manifest.json`` and friends) are *exports*, regenerated from
these tables. The database is authoritative.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from tarih_video_factory.db.base import Base, JsonPayload, TimestampTZ, UuidStr

__all__ = [
    "AssetRow",
    "GenerationJobRow",
    "PipelineRunRow",
    "ProjectRow",
    "QAResultRow",
    "ReviewDecisionRow",
    "ScriptDocumentRow",
    "ScriptSegmentRow",
    "ShotManifestRow",
    "ShotRow",
    "UsageRecordRow",
]


class ProjectRow(Base):
    """One documentary production."""

    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(16), default="tr")
    status: Mapped[str] = mapped_column(String(32), index=True)
    script_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    channel_config_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    character_registry_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    manifest_version: Mapped[int] = mapped_column(Integer, default=0)
    last_error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    last_error_message: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(TimestampTZ)
    updated_at: Mapped[datetime] = mapped_column(TimestampTZ)


class ScriptDocumentRow(Base):
    """The ingested script, stored whole so that offsets remain resolvable."""

    __tablename__ = "script_documents"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    script_hash: Mapped[str] = mapped_column(String(64), index=True)
    source_path: Mapped[str | None] = mapped_column(Text, default=None)
    language: Mapped[str] = mapped_column(String(16), default="tr")
    word_count: Mapped[int] = mapped_column(Integer)
    char_count: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonPayload)
    ingested_at: Mapped[datetime] = mapped_column(TimestampTZ)

    __table_args__ = (UniqueConstraint("project_id", "script_hash", name="uq_script_per_project"),)


class ScriptSegmentRow(Base):
    """One paragraph or heading, queryable by id and offset."""

    __tablename__ = "script_segments"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("script_documents.id", ondelete="CASCADE"), index=True
    )
    segment_id: Mapped[str] = mapped_column(String(16), index=True)
    section_id: Mapped[str | None] = mapped_column(String(16), default=None)
    order_index: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    word_count: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("document_id", "segment_id", name="uq_segment_per_document"),
    )


class ShotManifestRow(Base):
    """One version of the shot manifest."""

    __tablename__ = "shot_manifests"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    script_hash: Mapped[str] = mapped_column(String(64))
    channel_config_hash: Mapped[str] = mapped_column(String(64))
    character_registry_hash: Mapped[str] = mapped_column(String(64))
    planner_provider: Mapped[str] = mapped_column(String(32))
    planner_model: Mapped[str | None] = mapped_column(String(128), default=None)
    shot_count: Mapped[int] = mapped_column(Integer)
    total_estimated_duration_ms: Mapped[int] = mapped_column(Integer)
    editorial_rationale: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(TimestampTZ)
    updated_at: Mapped[datetime] = mapped_column(TimestampTZ)

    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_manifest_version_per_project"),
    )


class ShotRow(Base):
    """One shot. ``payload`` holds the full validated domain model."""

    __tablename__ = "shots"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    manifest_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("shot_manifests.id", ondelete="CASCADE"), index=True
    )
    shot_id: Mapped[str] = mapped_column(String(16), index=True)
    sequence_number: Mapped[int] = mapped_column(Integer)
    asset_type: Mapped[str] = mapped_column(String(32), index=True)
    source_strategy: Mapped[str] = mapped_column(String(32), index=True)
    visual_purpose: Mapped[str] = mapped_column(String(32))
    motion_strategy: Mapped[str] = mapped_column(String(32))
    qa_status: Mapped[str] = mapped_column(String(16), index=True)
    approval_status: Mapped[str] = mapped_column(String(32), index=True)
    requires_human_approval: Mapped[bool] = mapped_column(default=False)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), index=True, default=None)
    estimated_start_ms: Mapped[int] = mapped_column(Integer)
    estimated_end_ms: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonPayload)
    created_at: Mapped[datetime] = mapped_column(TimestampTZ)
    updated_at: Mapped[datetime] = mapped_column(TimestampTZ)

    __table_args__ = (UniqueConstraint("manifest_id", "shot_id", name="uq_shot_per_manifest"),)


class AssetRow(Base):
    """One generated or acquired file."""

    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    shot_id: Mapped[str] = mapped_column(String(16), index=True)
    version: Mapped[int] = mapped_column(Integer)
    asset_type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    approval_status: Mapped[str] = mapped_column(String(32), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128), default=None)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), index=True, default=None)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), index=True, default=None)
    original_path: Mapped[str | None] = mapped_column(Text, default=None)
    delivery_path: Mapped[str | None] = mapped_column(Text, default=None)
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonPayload)
    created_at: Mapped[datetime] = mapped_column(TimestampTZ)
    updated_at: Mapped[datetime] = mapped_column(TimestampTZ)

    __table_args__ = (
        UniqueConstraint("project_id", "shot_id", "version", name="uq_asset_version_per_shot"),
        Index("ix_assets_shot_prompt", "shot_id", "prompt_hash"),
    )


class GenerationJobRow(Base):
    """One provider attempt."""

    __tablename__ = "generation_jobs"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str] = mapped_column(UuidStr, index=True)
    shot_id: Mapped[str | None] = mapped_column(String(16), index=True, default=None)
    stage: Mapped[str] = mapped_column(String(32), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128), default=None)
    status: Mapped[str] = mapped_column(String(16), index=True)
    request_id: Mapped[str | None] = mapped_column(String(128), default=None)
    input_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    output_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    asset_path: Mapped[str | None] = mapped_column(Text, default=None)
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime | None] = mapped_column(TimestampTZ, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(TimestampTZ, default=None)
    created_at: Mapped[datetime] = mapped_column(TimestampTZ)


class QAResultRow(Base):
    """One QA check outcome."""

    __tablename__ = "qa_results"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    shot_id: Mapped[str] = mapped_column(String(16), index=True)
    asset_id: Mapped[str | None] = mapped_column(UuidStr, index=True, default=None)
    check_name: Mapped[str] = mapped_column(String(48), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(JsonPayload, default=dict)
    checked_at: Mapped[datetime] = mapped_column(TimestampTZ)


class ReviewDecisionRow(Base):
    """One human approval decision."""

    __tablename__ = "review_decisions"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    shot_id: Mapped[str] = mapped_column(String(16), index=True)
    asset_id: Mapped[str | None] = mapped_column(UuidStr, default=None)
    decision: Mapped[str] = mapped_column(String(32), index=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str] = mapped_column(String(64), default="human")
    decided_at: Mapped[datetime] = mapped_column(TimestampTZ)


class UsageRecordRow(Base):
    """Provider usage for one call. ``cost_usd`` stays NULL when cost is unknown."""

    __tablename__ = "usage_records"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str] = mapped_column(UuidStr, index=True)
    job_id: Mapped[str | None] = mapped_column(UuidStr, default=None)
    stage: Mapped[str] = mapped_column(String(32))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(128), default=None)
    operation: Mapped[str] = mapped_column(String(64))
    input_tokens: Mapped[int | None] = mapped_column(Integer, default=None)
    output_tokens: Mapped[int | None] = mapped_column(Integer, default=None)
    total_tokens: Mapped[int | None] = mapped_column(Integer, default=None)
    image_count: Mapped[int | None] = mapped_column(Integer, default=None)
    cost_usd: Mapped[float | None] = mapped_column(default=None)
    cost_is_known: Mapped[bool] = mapped_column(default=False)
    recorded_at: Mapped[datetime] = mapped_column(TimestampTZ)


class PipelineRunRow(Base):
    """One CLI invocation that advanced the pipeline."""

    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(UuidStr, primary_key=True)
    project_id: Mapped[str] = mapped_column(
        UuidStr, ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    stages: Mapped[dict[str, Any]] = mapped_column(JsonPayload, default=dict)
    status: Mapped[str] = mapped_column(String(16), index=True)
    entry_status: Mapped[str] = mapped_column(String(32))
    exit_status: Mapped[str | None] = mapped_column(String(32), default=None)
    dry_run: Mapped[bool] = mapped_column(default=False)
    forced: Mapped[bool] = mapped_column(default=False)
    text_provider: Mapped[str | None] = mapped_column(String(32), default=None)
    image_provider: Mapped[str | None] = mapped_column(String(32), default=None)
    error_code: Mapped[str | None] = mapped_column(String(64), default=None)
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    started_at: Mapped[datetime] = mapped_column(TimestampTZ)
    completed_at: Mapped[datetime | None] = mapped_column(TimestampTZ, default=None)
