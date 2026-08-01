"""Shared Pydantic base configuration for domain models.

Domain models are pure data: they import nothing from ``application``, ``ports``, ``adapters``
or ``db``, and they perform no I/O.

Assignment validation is intentionally *off*. Services mutate shots incrementally (attaching a
compiled prompt, appending an asset id, updating a status), and re-validating a partially updated
object would reject legitimate intermediate states. Instead, aggregates are re-validated at
persistence and export boundaries via :meth:`RevalidatingModel.revalidate`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Self

from pydantic import BaseModel, ConfigDict

__all__ = ["DomainModel", "RevalidatingModel", "utc_now"]


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(UTC)


class DomainModel(BaseModel):
    """Base class for every domain model."""

    model_config = ConfigDict(
        extra="forbid",
        validate_default=True,
        ser_json_bytes="base64",
        use_attribute_docstrings=True,
    )


class RevalidatingModel(DomainModel):
    """A domain aggregate that can be re-checked after in-place mutation."""

    def revalidate(self) -> Self:
        """Re-run full validation and return a validated copy.

        Called at persistence and export boundaries so that incremental mutation cannot smuggle
        an invalid aggregate into a stored artifact.
        """
        return type(self).model_validate(self.model_dump(mode="python"))
