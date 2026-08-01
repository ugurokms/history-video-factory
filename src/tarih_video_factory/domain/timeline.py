"""Timeline entries — the intermediate representation for every editor-facing export.

Phase 1 renders these as CSV and HTML. Phase 2 will render the same objects as OpenTimelineIO
or FCP XML, and phase 3 will feed a Premiere UXP panel. All timings are **estimated**.
"""

from __future__ import annotations

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetType,
    MotionStrategy,
    QAStatus,
    SourceStrategy,
    TransitionType,
)
from tarih_video_factory.domain.shot import SHOT_ID_PATTERN

__all__ = ["TimelineEntry"]


class TimelineEntry(DomainModel):
    """One clip position on the estimated edit timeline."""

    shot_id: str = Field(pattern=SHOT_ID_PATTERN)
    sequence_number: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    start_timecode: str = Field(pattern=r"^\d{2,}:\d{2}:\d{2}:\d{2}$")
    end_timecode: str = Field(pattern=r"^\d{2,}:\d{2}:\d{2}:\d{2}$")
    duration_seconds: float = Field(gt=0.0)
    fps: int = Field(gt=0)
    script_segment_ids: list[str] = Field(min_length=1)
    narration_text: str
    asset_type: AssetType
    source_strategy: SourceStrategy
    asset_path: str | None = None
    visual_purpose: str
    motion_strategy: MotionStrategy
    transition_in: TransitionType
    transition_out: TransitionType
    approval_status: ApprovalStatus
    qa_status: QAStatus
    timing_is_estimated: bool = Field(
        default=True,
        description="Always True in v0.1 — there is no voiceover alignment yet.",
    )

    @model_validator(mode="after")
    def _check_span(self) -> TimelineEntry:
        if self.end_ms <= self.start_ms:
            raise ValueError(f"{self.shot_id}: end_ms must exceed start_ms")
        return self
