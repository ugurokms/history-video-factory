"""ReviewRenderer port — the review page and the edit plan as view models.

Application services build these typed view models and hand them to a renderer. Keeping the
models here rather than in the adapter is what lets ``review_service`` and ``export_service``
stay free of any rendering technology: swapping Jinja for anything else changes one adapter.
"""

from __future__ import annotations

import base64
from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetType,
    MotionStrategy,
    QAStatus,
    SourceStrategy,
)
from tarih_video_factory.domain.timeline import TimelineEntry

__all__ = [
    "EditPlanModel",
    "ReviewCharacterModel",
    "ReviewPageModel",
    "ReviewRenderer",
    "ReviewShotModel",
    "data_uri",
]


def data_uri(payload: bytes | None, mime_type: str = "image/jpeg") -> str | None:
    """Return a ``data:`` URI for embedding, or ``None`` when there is nothing to embed."""
    if not payload:
        return None
    return f"data:{mime_type};base64,{base64.b64encode(payload).decode('ascii')}"


class ReviewCharacterModel(DomainModel):
    """A character as shown on a review card."""

    id: str
    display_name: str
    variant_label: str | None = None
    reference_path: str | None = None
    age_note: str | None = None


class ReviewShotModel(DomainModel):
    """Everything the review page shows for one shot."""

    shot_id: str
    sequence_number: int
    narration_text: str
    script_segment_ids: list[str]
    start_timecode: str
    end_timecode: str
    duration_seconds: float
    visual_purpose: str
    asset_type: AssetType
    source_strategy: SourceStrategy
    motion_strategy: MotionStrategy
    setting: str
    period_label: str
    image_data_uri: str | None = None
    image_relative_path: str | None = None
    placeholder_note: str | None = None
    canonical_prompt: str | None = None
    provider_prompt: str | None = None
    negative_constraints: list[str] = Field(default_factory=list)
    historical_constraints: list[str] = Field(default_factory=list)
    visual_direction_notes: list[str] = Field(default_factory=list)
    characters: list[ReviewCharacterModel] = Field(default_factory=list)
    qa_status: QAStatus
    qa_messages: list[str] = Field(default_factory=list)
    approval_status: ApprovalStatus
    requires_human_approval: bool = False
    reuse_of_shot_id: str | None = None


class ReviewPageModel(DomainModel):
    """The whole review page."""

    project_slug: str
    project_title: str
    channel_name: str
    generated_at: str
    manifest_version: int
    planner_provider: str
    image_provider: str
    script_hash: str
    channel_config_hash: str
    character_registry_hash: str
    total_duration_label: str
    fps: int
    editorial_rationale: str
    decisions_file_relative: str
    shots: list[ReviewShotModel]

    @property
    def shot_count(self) -> int:
        """Return how many shots are on the page."""
        return len(self.shots)


class EditPlanModel(DomainModel):
    """The editor-facing plan."""

    project_slug: str
    project_title: str
    channel_name: str
    generated_at: str
    fps: int
    total_duration_label: str
    manifest_version: int
    editorial_rationale: str
    csv_relative_path: str
    entries: list[TimelineEntry] = Field(default_factory=list)
    deferred_notes: list[str] = Field(default_factory=list)


@runtime_checkable
class ReviewRenderer(Protocol):
    """Renders review and edit-plan pages."""

    def render_review(self, model: ReviewPageModel) -> str:
        """Return the complete review page."""
        ...

    def render_edit_plan(self, model: EditPlanModel) -> str:
        """Return the complete edit plan page."""
        ...
