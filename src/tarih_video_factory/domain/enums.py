"""Workflow enumerations and the project state machine.

Every important workflow concept is an enum rather than a free string, so that exhaustive
handling can be checked and invalid states cannot be persisted.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType
from typing import Final

__all__ = [
    "ALLOWED_TRANSITIONS",
    "TERMINAL_STATUSES",
    "ApprovalStatus",
    "AssetStatus",
    "AssetType",
    "JobStatus",
    "LicenseStatus",
    "MotionStrategy",
    "PipelineStage",
    "QACheckName",
    "QASeverity",
    "QAStatus",
    "SegmentKind",
    "SourceStrategy",
    "TransitionType",
    "VisualPurpose",
    "WorkflowStatus",
    "is_transition_allowed",
]


class AssetType(StrEnum):
    """Kind of visual an individual shot resolves to."""

    AI_STILL = "AI_STILL"
    AI_VIDEO = "AI_VIDEO"
    ARCHIVAL_IMAGE = "ARCHIVAL_IMAGE"
    ARCHIVAL_DOCUMENT = "ARCHIVAL_DOCUMENT"
    HISTORICAL_MAP = "HISTORICAL_MAP"
    GENERATED_MAP = "GENERATED_MAP"
    PORTRAIT = "PORTRAIT"
    TEXT_CARD = "TEXT_CARD"
    TIMELINE_GRAPHIC = "TIMELINE_GRAPHIC"
    REUSE_WITH_CROP = "REUSE_WITH_CROP"


class SourceStrategy(StrEnum):
    """How the visual for a shot is obtained."""

    GENERATE = "GENERATE"
    ARCHIVE_SEARCH = "ARCHIVE_SEARCH"
    MAP_RENDER = "MAP_RENDER"
    REUSE = "REUSE"
    MANUAL = "MANUAL"


class SegmentKind(StrEnum):
    """Structural role of an ingested script segment."""

    HEADING = "HEADING"
    PARAGRAPH = "PARAGRAPH"


class WorkflowStatus(StrEnum):
    """Lifecycle state of a project."""

    CREATED = "CREATED"
    INGESTED = "INGESTED"
    PLANNING = "PLANNING"
    PLAN_READY = "PLAN_READY"
    PLAN_APPROVED = "PLAN_APPROVED"
    GENERATING = "GENERATING"
    QA_PENDING = "QA_PENDING"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    APPROVED = "APPROVED"
    EXPORTED = "EXPORTED"
    FAILED = "FAILED"


class ApprovalStatus(StrEnum):
    """Human review outcome for a shot or asset."""

    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REGENERATE = "REGENERATE"
    MANUAL_REPLACEMENT_REQUIRED = "MANUAL_REPLACEMENT_REQUIRED"


class LicenseStatus(StrEnum):
    """Licensing state of externally sourced material.

    ``UNKNOWN`` must never be interpreted as approved. See :func:`license_permits_auto_approval`.
    """

    PUBLIC_DOMAIN = "PUBLIC_DOMAIN"
    CC0 = "CC0"
    CC_BY = "CC_BY"
    RESTRICTED = "RESTRICTED"
    UNKNOWN = "UNKNOWN"


def license_permits_auto_approval(status: LicenseStatus) -> bool:
    """Return ``True`` only for licences that may be auto-approved without human sign-off."""
    return status in {LicenseStatus.PUBLIC_DOMAIN, LicenseStatus.CC0}


class QAStatus(StrEnum):
    """Aggregated technical QA state of a shot or asset."""

    PENDING = "PENDING"
    PASS = "PASS"  # noqa: S105  # a QA outcome, not a credential
    WARN = "WARN"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


class QASeverity(StrEnum):
    """Severity of an individual QA check outcome."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class QACheckName(StrEnum):
    """Technical QA checks implemented in the MVP."""

    FILE_EXISTS = "FILE_EXISTS"
    FILE_OPENS = "FILE_OPENS"
    VALID_FORMAT = "VALID_FORMAT"
    NON_ZERO_DIMENSIONS = "NON_ZERO_DIMENSIONS"
    ASPECT_RATIO = "ASPECT_RATIO"
    DELIVERY_RESOLUTION = "DELIVERY_RESOLUTION"
    NOT_ALL_BLACK = "NOT_ALL_BLACK"
    NOT_BLANK = "NOT_BLANK"
    CHECKSUM_AVAILABLE = "CHECKSUM_AVAILABLE"
    NO_DUPLICATE_CHECKSUM = "NO_DUPLICATE_CHECKSUM"


class AssetStatus(StrEnum):
    """Lifecycle of a concrete asset file."""

    PENDING = "PENDING"
    GENERATING = "GENERATING"
    READY = "READY"
    FAILED = "FAILED"
    SUPERSEDED = "SUPERSEDED"


class JobStatus(StrEnum):
    """Lifecycle of a single provider job."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


class MotionStrategy(StrEnum):
    """How the editor should animate a still, or whether real motion is required."""

    STATIC = "STATIC"
    KEN_BURNS_IN = "KEN_BURNS_IN"
    KEN_BURNS_OUT = "KEN_BURNS_OUT"
    PAN_LEFT = "PAN_LEFT"
    PAN_RIGHT = "PAN_RIGHT"
    PARALLAX = "PARALLAX"
    AI_VIDEO = "AI_VIDEO"


class TransitionType(StrEnum):
    """Editor-facing transition guidance."""

    CUT = "CUT"
    CROSS_DISSOLVE = "CROSS_DISSOLVE"
    DIP_TO_BLACK = "DIP_TO_BLACK"
    FADE_IN = "FADE_IN"
    FADE_OUT = "FADE_OUT"


class VisualPurpose(StrEnum):
    """Editorial reason a shot exists."""

    ESTABLISHING = "ESTABLISHING"
    CHARACTER_FOCUS = "CHARACTER_FOCUS"
    EVENT_DEPICTION = "EVENT_DEPICTION"
    DOCUMENT_EVIDENCE = "DOCUMENT_EVIDENCE"
    GEOGRAPHIC_CONTEXT = "GEOGRAPHIC_CONTEXT"
    ATMOSPHERE = "ATMOSPHERE"
    DETAIL_INSERT = "DETAIL_INSERT"
    CONSEQUENCE = "CONSEQUENCE"
    TRANSITION_BEAT = "TRANSITION_BEAT"


class PipelineStage(StrEnum):
    """Named stages, used for structured logging and pipeline run records."""

    INIT = "INIT"
    INGEST = "INGEST"
    PLAN = "PLAN"
    COMPILE_PROMPTS = "COMPILE_PROMPTS"
    GENERATE = "GENERATE"
    QA = "QA"
    REVIEW = "REVIEW"
    IMPORT_DECISIONS = "IMPORT_DECISIONS"
    EXPORT = "EXPORT"


TERMINAL_STATUSES: Final[frozenset[WorkflowStatus]] = frozenset(
    {WorkflowStatus.EXPORTED, WorkflowStatus.FAILED}
)

_TRANSITIONS: dict[WorkflowStatus, frozenset[WorkflowStatus]] = {
    WorkflowStatus.CREATED: frozenset({WorkflowStatus.INGESTED, WorkflowStatus.FAILED}),
    WorkflowStatus.INGESTED: frozenset(
        {WorkflowStatus.INGESTED, WorkflowStatus.PLANNING, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.PLANNING: frozenset(
        {WorkflowStatus.PLAN_READY, WorkflowStatus.PLANNING, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.PLAN_READY: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.PLANNING,
            WorkflowStatus.PLAN_APPROVED,
            WorkflowStatus.GENERATING,
            WorkflowStatus.FAILED,
        }
    ),
    WorkflowStatus.PLAN_APPROVED: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.GENERATING,
            WorkflowStatus.PLANNING,
            WorkflowStatus.FAILED,
        }
    ),
    WorkflowStatus.GENERATING: frozenset(
        {WorkflowStatus.QA_PENDING, WorkflowStatus.GENERATING, WorkflowStatus.FAILED}
    ),
    WorkflowStatus.QA_PENDING: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.HUMAN_REVIEW,
            WorkflowStatus.GENERATING,
            WorkflowStatus.QA_PENDING,
            WorkflowStatus.FAILED,
        }
    ),
    WorkflowStatus.HUMAN_REVIEW: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.APPROVED,
            WorkflowStatus.GENERATING,
            WorkflowStatus.PLANNING,
            WorkflowStatus.HUMAN_REVIEW,
            WorkflowStatus.FAILED,
        }
    ),
    WorkflowStatus.APPROVED: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.EXPORTED,
            WorkflowStatus.HUMAN_REVIEW,
            WorkflowStatus.FAILED,
        }
    ),
    # Exporting is not the end of the road: the creator revises the script and runs it again.
    WorkflowStatus.EXPORTED: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.PLANNING,
            WorkflowStatus.HUMAN_REVIEW,
            WorkflowStatus.GENERATING,
        }
    ),
    WorkflowStatus.FAILED: frozenset(
        {
            WorkflowStatus.INGESTED,
            WorkflowStatus.PLANNING,
            WorkflowStatus.GENERATING,
            WorkflowStatus.QA_PENDING,
            WorkflowStatus.HUMAN_REVIEW,
        }
    ),
}

ALLOWED_TRANSITIONS: Final[Mapping[WorkflowStatus, frozenset[WorkflowStatus]]] = MappingProxyType(
    _TRANSITIONS
)
"""Read-only adjacency map of the project state machine."""


def is_transition_allowed(current: WorkflowStatus, target: WorkflowStatus) -> bool:
    """Return whether ``current -> target`` is a legal workflow transition.

    A self-transition is legal only where re-running a stage is meaningful (for example
    re-ingesting or re-planning); ``CREATED -> EXPORTED`` is never legal.
    """
    return target in _TRANSITIONS[current]
