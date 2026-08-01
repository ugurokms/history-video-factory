"""Human review decisions.

v0.1 review is static: the HTML page is read-only and decisions round-trip through a small
``review_decisions.json`` file that the creator edits by hand.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field, RootModel

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import ApprovalStatus
from tarih_video_factory.domain.shot import SHOT_ID_PATTERN

__all__ = ["ReviewDecision", "ReviewDecisionFile", "ReviewDecisionInput"]


class ReviewDecision(DomainModel):
    """A persisted approval decision for one shot."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    shot_id: str = Field(pattern=SHOT_ID_PATTERN)
    asset_id: UUID | None = None
    decision: ApprovalStatus
    comment: str = ""
    decided_by: str = Field(default="human", description="Reserved for future multi-user review.")
    decided_at: datetime = Field(default_factory=utc_now)


class ReviewDecisionInput(DomainModel):
    """One entry of the hand-edited ``review_decisions.json`` file."""

    decision: ApprovalStatus
    comment: str = ""


class ReviewDecisionFile(RootModel[dict[str, ReviewDecisionInput]]):
    """The whole decisions file: ``{"S001": {"decision": "APPROVED", "comment": ""}}``."""

    root: dict[str, ReviewDecisionInput] = Field(default_factory=dict)

    def items(self) -> list[tuple[str, ReviewDecisionInput]]:
        """Return decisions in shot-id order."""
        return sorted(self.root.items())

    def __len__(self) -> int:
        return len(self.root)
