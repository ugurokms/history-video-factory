"""TextPlanner port — the only semantic-judgement step in the v0.1 pipeline.

A planner turns the ingested script plus the channel and character configuration into a
validated :class:`~tarih_video_factory.domain.shot.ShotManifest`. It must not invent narration:
every shot's text has to be a real slice of the source script. Interpretation belongs in
``visual_direction_notes``, explicitly labelled as visual direction rather than historical fact.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from uuid import UUID

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.channel import ChannelConfig
from tarih_video_factory.domain.character import CharacterRegistry
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import ShotManifest
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["PlannerUsage", "ShotPlanRequest", "ShotPlanResult", "TextPlanner"]


class ShotPlanRequest(DomainModel):
    """Everything a planner is allowed to see."""

    project_id: UUID
    script: ScriptDocument
    channel: ChannelConfig
    characters: CharacterRegistry
    channel_config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    character_registry_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_shot_seconds: float = Field(gt=0.0)
    min_shot_seconds: float = Field(gt=0.0)
    max_shot_seconds: float = Field(gt=0.0)
    max_shots: int = Field(ge=1)
    manifest_version: int = Field(default=1, ge=1)


class PlannerUsage(DomainModel):
    """Token usage reported by the planner, when available."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    request_id: str | None = None
    attempts: int = Field(default=1, ge=1)


class ShotPlanResult(DomainModel):
    """A validated manifest plus operational metadata."""

    manifest: ShotManifest
    usage: PlannerUsage = Field(default_factory=PlannerUsage)


@runtime_checkable
class TextPlanner(Protocol):
    """Turns a script into a shot manifest."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def plan(self, request: ShotPlanRequest) -> ShotPlanResult:
        """Produce a validated shot manifest.

        Raises:
            PlanningError: when the planner cannot return output that validates against the
                schema within the configured bounded retry count.
        """
        ...
