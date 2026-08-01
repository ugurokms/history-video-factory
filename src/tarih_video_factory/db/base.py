"""SQLAlchemy declarative base and shared column conventions.

Types are chosen to be PostgreSQL-compatible: UUIDs are stored as ``String(36)``, timestamps as
``DateTime(timezone=True)``, and structured payloads as portable ``JSON``. Nothing here is
SQLite-specific, so moving the MVP database to PostgreSQL is a URL change plus a migration run.

Persistence style: each aggregate table keeps *queryable scalar columns* (status, sequence
number, hashes, foreign keys) alongside a ``payload`` JSON column holding the full validated
domain model. Repositories always return typed domain objects — the JSON column is a storage
detail and never leaks upward.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, MetaData, String
from sqlalchemy.orm import DeclarativeBase, mapped_column
from sqlalchemy.types import JSON

__all__ = ["Base", "JsonPayload", "TimestampTZ", "UuidStr", "as_utc", "uuid_column"]

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

#: 36 characters: the canonical hyphenated UUID string form.
UuidStr = String(36)

#: Timezone-aware timestamps. SQLite drops the offset on write, so :func:`as_utc` re-attaches it.
TimestampTZ = DateTime(timezone=True)

#: Portable JSON; maps to ``JSONB`` under PostgreSQL when the dialect is configured for it.
JsonPayload = JSON


class Base(DeclarativeBase):
    """Declarative base with a deterministic constraint naming convention.

    Deterministic names are required for Alembic to emit reversible migrations.
    """

    metadata = MetaData(naming_convention=NAMING_CONVENTION)

    type_annotation_map: dict[type, Any] = {  # noqa: RUF012  # SQLAlchemy declarative contract
        datetime: TimestampTZ,
        dict[str, Any]: JsonPayload,
    }


def uuid_column(**kwargs: Any) -> Any:
    """Return a mapped column suitable for storing a UUID string."""
    return mapped_column(UuidStr, **kwargs)


def as_utc(value: datetime | None) -> datetime | None:
    """Re-attach UTC to a datetime read back from a backend that drops the offset."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
