"""Project lifecycle and the validated state machine."""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import Engine

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.config import (
    DEFAULT_CHANNEL_RESOURCE,
    DEFAULT_CHARACTERS_RESOURCE,
    Settings,
    canonical_hash,
    load_channel_config,
    load_character_registry,
    packaged_default_path,
)
from tarih_video_factory.db.repositories import ProjectRepository
from tarih_video_factory.db.session import ensure_schema, make_engine, session_scope
from tarih_video_factory.domain.channel import ChannelConfig
from tarih_video_factory.domain.character import CharacterRegistry
from tarih_video_factory.domain.enums import WorkflowStatus, is_transition_allowed
from tarih_video_factory.domain.project import Project, is_valid_slug
from tarih_video_factory.exceptions import (
    ConfigurationError,
    ProjectNotFoundError,
    StateTransitionError,
    ValidationError,
)
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.storage import Storage

__all__ = ["CHANNEL_FILENAME", "CHARACTERS_FILENAME", "ProjectService"]

_log = get_logger(__name__)

CHANNEL_FILENAME = "channel.yaml"
CHARACTERS_FILENAME = "characters.yaml"


class ProjectService:
    """Creates, opens and advances projects."""

    def __init__(self, settings: Settings, storage: Storage, clock: Clock) -> None:
        self._settings = settings
        self._storage = storage
        self._clock = clock
        # One engine (and one migration run) per database file. Creating an engine per call
        # leaked connection pools and, on Windows, kept the SQLite file locked against
        # deletion.
        self._engines: dict[Path, Engine] = {}

    def _engine_for(self, database_path: Path) -> Engine:
        """Return the cached engine for a project database, migrating it on first use."""
        resolved = database_path.resolve()
        engine = self._engines.get(resolved)
        if engine is None:
            engine = make_engine(database_path)
            ensure_schema(database_path)
            self._engines[resolved] = engine
        return engine

    def dispose(self) -> None:
        """Close every open database connection.

        Call this before deleting a workspace; Windows refuses to unlink an open file.
        """
        for engine in self._engines.values():
            engine.dispose()
        self._engines.clear()

    # -- creation ------------------------------------------------------------------------------

    def create(
        self,
        slug: str,
        *,
        title: str | None = None,
        example: str | None = None,
        exist_ok: bool = False,
    ) -> ProjectContext:
        """Create a project workspace, seed its configuration and open it.

        Args:
            slug: Directory-safe project identifier.
            title: Human-readable title; defaults to the slug.
            example: Name of a directory under ``examples/`` to seed configuration from.
            exist_ok: Return the existing project instead of failing when it already exists.

        Raises:
            ValidationError: when the slug is not directory-safe or the project already exists.
        """
        if not is_valid_slug(slug):
            raise ValidationError(
                f"invalid project slug {slug!r}: use lowercase letters, digits, '-' and '_'"
            )
        if self._storage.project_exists(slug):
            if not exist_ok:
                raise ValidationError(f"project {slug!r} already exists")
            return self.open(slug)

        layout = self._storage.create_project(slug)
        self._seed_configuration(slug, example)

        engine = self._engine_for(layout.database_path)
        now = self._clock.now()
        channel, characters, channel_hash, characters_hash = self._load_configuration(slug)
        project = Project(
            slug=slug,
            title=title or channel.channel.name or slug,
            language=channel.channel.language,
            status=WorkflowStatus.CREATED,
            channel_config_hash=channel_hash,
            character_registry_hash=characters_hash,
            created_at=now,
            updated_at=now,
        )
        with session_scope(engine) as session:
            ProjectRepository(session).add(project)

        _log.info("project.created", project_id=project.id, slug=slug, example=example)
        return ProjectContext(
            project=project,
            layout=layout,
            engine=engine,
            channel=channel,
            characters=characters,
            channel_config_hash=channel_hash,
            character_registry_hash=characters_hash,
        )

    def open(self, slug: str) -> ProjectContext:
        """Open an existing project.

        Raises:
            ProjectNotFoundError: when the workspace or its project row is missing.
        """
        if not self._storage.project_exists(slug):
            raise ProjectNotFoundError(
                f"project {slug!r} not found. Create it with: tarih-video-factory init {slug}"
            )
        layout = self._storage.layout(slug)
        engine = self._engine_for(layout.database_path)

        with session_scope(engine) as session:
            project = ProjectRepository(session).get_by_slug(slug)
        if project is None:
            raise ProjectNotFoundError(
                f"project directory {slug!r} exists but holds no project record; "
                "the workspace may be corrupt"
            )

        channel, characters, channel_hash, characters_hash = self._load_configuration(slug)
        return ProjectContext(
            project=project,
            layout=layout,
            engine=engine,
            channel=channel,
            characters=characters,
            channel_config_hash=channel_hash,
            character_registry_hash=characters_hash,
        )

    def exists(self, slug: str) -> bool:
        """Return whether the project workspace exists."""
        return self._storage.project_exists(slug)

    # -- state ---------------------------------------------------------------------------------

    def transition(self, context: ProjectContext, target: WorkflowStatus) -> ProjectContext:
        """Move the project to ``target``, rejecting illegal transitions.

        Raises:
            StateTransitionError: when the edge is not in the state machine.
        """
        current = context.project.status
        if not is_transition_allowed(current, target):
            raise StateTransitionError(
                f"cannot move project {context.slug} from {current.value} to {target.value}"
            )
        updated = context.project.model_copy(
            update={
                "status": target,
                "updated_at": self._clock.now(),
                "last_error_code": None,
                "last_error_message": None,
            }
        )
        with session_scope(context.engine) as session:
            ProjectRepository(session).update(updated)
        _log.info(
            "project.transition",
            project_id=updated.id,
            from_status=current.value,
            to_status=target.value,
        )
        return context.with_project(updated)

    def record_failure(self, context: ProjectContext, *, code: str, message: str) -> ProjectContext:
        """Mark the project failed and store a sanitised error summary."""
        updated = context.project.model_copy(
            update={
                "status": WorkflowStatus.FAILED,
                "last_error_code": code,
                "last_error_message": message[:2000],
                "updated_at": self._clock.now(),
            }
        )
        with session_scope(context.engine) as session:
            ProjectRepository(session).update(updated)
        _log.error("project.failed", project_id=updated.id, error_code=code)
        return context.with_project(updated)

    def save(self, context: ProjectContext, project: Project) -> ProjectContext:
        """Persist project field changes that are not status transitions."""
        updated = project.model_copy(update={"updated_at": self._clock.now()})
        with session_scope(context.engine) as session:
            ProjectRepository(session).update(updated)
        return context.with_project(updated)

    # -- configuration --------------------------------------------------------------------------

    def _seed_configuration(self, slug: str, example: str | None) -> None:
        """Copy channel and character configuration into the new workspace."""
        layout = self._storage.layout(slug)
        sources = self._configuration_sources(example)
        for filename, source in sources.items():
            destination = layout.config_dir / filename
            if destination.exists():
                continue
            try:
                shutil.copyfile(source, destination)
            except OSError as exc:
                raise ConfigurationError(f"could not seed {filename} from {source}: {exc}") from exc

        if example is not None:
            self._seed_reference_images(slug, example)

    def _configuration_sources(self, example: str | None) -> dict[str, Path]:
        packaged = {
            CHANNEL_FILENAME: packaged_default_path(DEFAULT_CHANNEL_RESOURCE),
            CHARACTERS_FILENAME: packaged_default_path(DEFAULT_CHARACTERS_RESOURCE),
        }
        if example is None:
            return packaged

        example_config = self._settings.examples_root / example / "config"
        if not example_config.is_dir():
            raise ConfigurationError(f"example configuration not found: {example_config}")
        resolved = dict(packaged)
        for filename in (CHANNEL_FILENAME, CHARACTERS_FILENAME):
            candidate = example_config / filename
            if candidate.is_file():
                resolved[filename] = candidate
        return resolved

    def _seed_reference_images(self, slug: str, example: str) -> None:
        """Copy any character reference images shipped with an example."""
        source = self._settings.examples_root / example / "config" / "references"
        if not source.is_dir():
            return
        destination = self._storage.layout(slug).config_dir / "references"
        try:
            shutil.copytree(source, destination, dirs_exist_ok=True)
        except OSError as exc:  # pragma: no cover - filesystem dependent
            raise ConfigurationError(f"could not copy reference images: {exc}") from exc

    def _load_configuration(self, slug: str) -> tuple[ChannelConfig, CharacterRegistry, str, str]:
        layout = self._storage.layout(slug)
        channel_path = self._settings.channel_config_path or layout.config_dir / CHANNEL_FILENAME
        characters_path = (
            self._settings.character_registry_path or layout.config_dir / CHARACTERS_FILENAME
        )
        channel = load_channel_config(channel_path)
        characters = load_character_registry(characters_path)
        return channel, characters, canonical_hash(channel), canonical_hash(characters)
