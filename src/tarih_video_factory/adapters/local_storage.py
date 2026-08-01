"""Local filesystem storage adapter.

Writes are atomic: content goes to a temporary file in the destination directory and is then
``os.replace``-d into place. An interrupted run therefore never leaves a half-written artifact,
and a reader never observes a partial file.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from tarih_video_factory.exceptions import StorageError
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.storage import PROJECT_SUBDIRECTORIES, ProjectLayout

__all__ = ["LocalStorage"]

_log = get_logger(__name__)

_VERSION_RE = re.compile(r"^(?P<shot>S\d{3,})_v(?P<version>\d{3,})_")


class LocalStorage:
    """A project workspace rooted at ``<projects_root>/<slug>``."""

    def __init__(self, projects_root: Path) -> None:
        self._root = Path(projects_root)

    @property
    def projects_root(self) -> Path:
        """Return the directory that holds every project workspace."""
        return self._root

    def layout(self, slug: str) -> ProjectLayout:
        """Return the resolved paths for ``slug`` without touching the filesystem."""
        return ProjectLayout(self._root / slug)

    def project_exists(self, slug: str) -> bool:
        """Return whether the project workspace exists."""
        return self.layout(slug).root.is_dir()

    def create_project(self, slug: str) -> ProjectLayout:
        """Create the workspace directory tree. Idempotent."""
        layout = self.layout(slug)
        try:
            for relative in PROJECT_SUBDIRECTORIES:
                (layout.root / relative).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"could not create project workspace {layout.root}: {exc}") from exc
        return layout

    # -- atomic writes -----------------------------------------------------------------------

    def write_bytes(self, path: Path, data: bytes) -> None:
        """Atomically write ``data`` to ``path``, creating parent directories."""
        self._atomic_write(path, data)

    def write_text(self, path: Path, text: str) -> None:
        """Atomically write UTF-8 ``text`` to ``path``, creating parent directories."""
        self._atomic_write(path, text.encode("utf-8"))

    def read_bytes(self, path: Path) -> bytes:
        """Read the whole file."""
        try:
            return path.read_bytes()
        except OSError as exc:
            raise StorageError(f"could not read {path}: {exc}") from exc

    def _atomic_write(self, path: Path, data: bytes) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temp_name = tempfile.mkstemp(
                dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp"
            )
            temp_path = Path(temp_name)
            try:
                with os.fdopen(handle, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                temp_path.replace(path)
            except BaseException:
                temp_path.unlink(missing_ok=True)
                raise
        except OSError as exc:
            raise StorageError(f"could not write {path}: {exc}") from exc

    # -- asset naming ------------------------------------------------------------------------

    def next_asset_version(self, slug: str, shot_id: str) -> int:
        """Return the next unused asset version number for ``shot_id`` (1-based).

        Both the originals and the delivery directories are scanned so that a version is never
        reused even if one half of a pair was written before an interruption.
        """
        layout = self.layout(slug)
        highest = 0
        for directory in (layout.originals_dir, layout.delivery_dir):
            if not directory.is_dir():
                continue
            for entry in directory.iterdir():
                match = _VERSION_RE.match(entry.name)
                if match and match.group("shot") == shot_id:
                    highest = max(highest, int(match.group("version")))
        return highest + 1

    def original_asset_path(self, slug: str, shot_id: str, version: int, provider: str) -> Path:
        """Return the path for unmodified provider output."""
        name = f"{shot_id}_v{version:03d}_{provider}_original.png"
        return self.layout(slug).originals_dir / name

    def delivery_asset_path(
        self, slug: str, shot_id: str, version: int, width: int, height: int
    ) -> Path:
        """Return the path for the standardised delivery copy."""
        name = f"{shot_id}_v{version:03d}_delivery_{width}x{height}.png"
        return self.layout(slug).delivery_dir / name

    def relative(self, slug: str, path: Path) -> str:
        """Return ``path`` as a project-relative POSIX string, for storage in the manifest."""
        root = self.layout(slug).root.resolve()
        try:
            return path.resolve().relative_to(root).as_posix()
        except ValueError:
            return path.as_posix()

    def resolve(self, slug: str, relative_path: str) -> Path:
        """Return the absolute path for a project-relative POSIX string."""
        return self.layout(slug).root / Path(relative_path)
