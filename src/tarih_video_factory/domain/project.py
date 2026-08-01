"""The Project aggregate and its validated state machine."""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import WorkflowStatus, is_transition_allowed

__all__ = ["PROJECT_SLUG_PATTERN", "Project", "is_valid_slug"]

PROJECT_SLUG_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,63}$"
_SLUG_RE = re.compile(PROJECT_SLUG_PATTERN)


def is_valid_slug(slug: str) -> bool:
    """Return whether ``slug`` is a usable project directory name."""
    return bool(_SLUG_RE.match(slug))


class Project(DomainModel):
    """One documentary production."""

    id: UUID = Field(default_factory=uuid4)
    slug: str = Field(pattern=PROJECT_SLUG_PATTERN)
    title: str = Field(min_length=1)
    language: str = "tr"
    status: WorkflowStatus = WorkflowStatus.CREATED
    script_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    channel_config_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    character_registry_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    manifest_version: int = Field(default=0, ge=0)
    last_error_code: str | None = None
    last_error_message: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def can_transition_to(self, target: WorkflowStatus) -> bool:
        """Return whether the project may move to ``target`` from its current status."""
        return is_transition_allowed(self.status, target)
