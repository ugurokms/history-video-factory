"""Engine creation, transaction boundaries and schema migration.

Each project owns its own SQLite database at ``projects/<slug>/project.db``. Alembic is the
authoritative schema tool: :func:`ensure_schema` runs ``upgrade head`` against a project
database when it is opened, so a project created by an older version is migrated in place.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from tarih_video_factory.exceptions import StorageError
from tarih_video_factory.logging import get_logger

__all__ = ["ensure_schema", "make_engine", "migrations_directory", "session_scope", "sqlite_url"]

_log = get_logger(__name__)

_MIGRATIONS_ENV_VAR = "TVF_MIGRATIONS_PATH"


def migrations_directory() -> Path:
    """Locate the Alembic migration environment.

    Resolution order: the ``TVF_MIGRATIONS_PATH`` override, the repository-root ``migrations/``
    directory (development checkout), then the copy force-included in the installed wheel.
    """
    override = os.environ.get(_MIGRATIONS_ENV_VAR)
    if override:
        candidate = Path(override)
        if candidate.is_dir():
            return candidate
        raise StorageError(f"{_MIGRATIONS_ENV_VAR} does not point at a directory: {candidate}")

    package_dir = Path(__file__).resolve().parent.parent
    for candidate in (
        package_dir.parent.parent / "migrations",  # src-layout development checkout
        package_dir / "_migrations",  # force-included in the wheel
    ):
        if (candidate / "env.py").is_file():
            return candidate

    raise StorageError(
        "Alembic migration environment not found. Set TVF_MIGRATIONS_PATH to the "
        "'migrations' directory."
    )


def sqlite_url(db_path: Path) -> str:
    """Return the SQLAlchemy URL for a SQLite file."""
    return f"sqlite+pysqlite:///{db_path.as_posix()}"


def make_engine(db_path: Path, *, echo: bool = False) -> Engine:
    """Create an engine for a project database, enabling SQLite foreign-key enforcement."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        sqlite_url(db_path),
        echo=echo,
        future=True,
        connect_args={"timeout": 30.0},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()

    return engine


def ensure_schema(db_path: Path) -> None:
    """Bring a project database up to the latest migration.

    Raises:
        StorageError: when the migration environment is missing or the upgrade fails.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    config = Config()
    config.set_main_option("script_location", str(migrations_directory()))
    config.set_main_option("sqlalchemy.url", sqlite_url(db_path))
    config.attributes["configure_logger"] = False
    # Alembic narrates every upgrade at INFO. Opening a project is routine, so that chatter
    # would drown the pipeline's own events on the console.
    alembic_logger = logging.getLogger("alembic")
    previous_level = alembic_logger.level
    alembic_logger.setLevel(logging.WARNING)
    try:
        command.upgrade(config, "head")
    except SQLAlchemyError as exc:
        raise StorageError(f"database migration failed for {db_path}: {exc}") from exc
    finally:
        alembic_logger.setLevel(previous_level)
    _log.debug("schema.ready", database=db_path)


@contextmanager
def session_scope(engine: Engine) -> Iterator[Session]:
    """Provide a transactional scope: commit on success, roll back on any exception."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
