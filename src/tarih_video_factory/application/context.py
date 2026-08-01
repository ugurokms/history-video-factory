"""Per-project execution context.

Bundles the things every stage needs — the project row, its resolved paths, its database engine
and its validated editorial configuration together with the hashes those configurations produce.
Passing one object keeps service signatures honest and makes traceability automatic: any
artifact a stage writes can record the exact hashes it was produced from.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine

from tarih_video_factory.domain.channel import ChannelConfig
from tarih_video_factory.domain.character import CharacterRegistry
from tarih_video_factory.domain.project import Project
from tarih_video_factory.ports.storage import ProjectLayout

__all__ = ["ProjectContext"]


@dataclass(frozen=True)
class ProjectContext:
    """Everything a pipeline stage needs to act on one project."""

    project: Project
    layout: ProjectLayout
    engine: Engine
    channel: ChannelConfig
    characters: CharacterRegistry
    channel_config_hash: str
    character_registry_hash: str

    @property
    def slug(self) -> str:
        """Return the project slug."""
        return self.project.slug

    def with_project(self, project: Project) -> ProjectContext:
        """Return a copy carrying an updated project row."""
        return ProjectContext(
            project=project,
            layout=self.layout,
            engine=self.engine,
            channel=self.channel,
            characters=self.characters,
            channel_config_hash=self.channel_config_hash,
            character_registry_hash=self.character_registry_hash,
        )
