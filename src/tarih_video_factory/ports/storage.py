"""Storage port — the project workspace on disk.

Implementations own the directory layout, atomic writes and asset version allocation. Nothing
above this port may build a path by string concatenation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

__all__ = ["PROJECT_SUBDIRECTORIES", "ProjectLayout", "Storage"]

#: Every project gets exactly these directories.
PROJECT_SUBDIRECTORIES: tuple[str, ...] = (
    "input",
    "config",
    "planning",
    "prompts",
    "research",
    "assets/originals",
    "assets/delivery",
    "assets/references",
    "review",
    "exports",
    "logs",
)


class ProjectLayout:
    """Resolved paths for one project workspace."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @property
    def input_dir(self) -> Path:
        """Directory holding the ingested source script."""
        return self.root / "input"

    @property
    def config_dir(self) -> Path:
        """Directory holding channel and character configuration."""
        return self.root / "config"

    @property
    def planning_dir(self) -> Path:
        """Directory holding the script document and shot manifest artifacts."""
        return self.root / "planning"

    @property
    def prompts_dir(self) -> Path:
        """Directory holding compiled prompts."""
        return self.root / "prompts"

    @property
    def research_dir(self) -> Path:
        """Reserved for future archival research output."""
        return self.root / "research"

    @property
    def originals_dir(self) -> Path:
        """Directory holding unmodified provider output."""
        return self.root / "assets" / "originals"

    @property
    def delivery_dir(self) -> Path:
        """Directory holding standardised delivery copies."""
        return self.root / "assets" / "delivery"

    @property
    def references_dir(self) -> Path:
        """Directory holding character reference images."""
        return self.root / "assets" / "references"

    @property
    def review_dir(self) -> Path:
        """Directory holding the review page and the decisions file."""
        return self.root / "review"

    @property
    def exports_dir(self) -> Path:
        """Directory holding editor-facing exports."""
        return self.root / "exports"

    @property
    def logs_dir(self) -> Path:
        """Directory holding structured run logs."""
        return self.root / "logs"

    @property
    def database_path(self) -> Path:
        """Path of the project SQLite database."""
        return self.root / "project.db"


@runtime_checkable
class Storage(Protocol):
    """Filesystem operations for a project workspace."""

    def layout(self, slug: str) -> ProjectLayout:
        """Return the resolved paths for ``slug`` without touching the filesystem."""
        ...

    def project_exists(self, slug: str) -> bool:
        """Return whether the project workspace exists."""
        ...

    def create_project(self, slug: str) -> ProjectLayout:
        """Create the workspace directory tree. Idempotent."""
        ...

    def write_bytes(self, path: Path, data: bytes) -> None:
        """Atomically write ``data`` to ``path``, creating parent directories."""
        ...

    def write_text(self, path: Path, text: str) -> None:
        """Atomically write UTF-8 ``text`` to ``path``, creating parent directories."""
        ...

    def read_bytes(self, path: Path) -> bytes:
        """Read the whole file."""
        ...

    def next_asset_version(self, slug: str, shot_id: str) -> int:
        """Return the next unused asset version number for ``shot_id`` (1-based)."""
        ...

    def original_asset_path(self, slug: str, shot_id: str, version: int, provider: str) -> Path:
        """Return the path for unmodified provider output."""
        ...

    def delivery_asset_path(
        self, slug: str, shot_id: str, version: int, width: int, height: int
    ) -> Path:
        """Return the path for the standardised delivery copy."""
        ...

    def relative(self, slug: str, path: Path) -> str:
        """Return ``path`` as a project-relative POSIX string, for storage in the manifest."""
        ...
