"""Clock port — injectable time, so that tests are deterministic."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol, runtime_checkable

__all__ = ["Clock", "FixedClock", "SystemClock"]


@runtime_checkable
class Clock(Protocol):
    """A source of the current UTC time."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC time."""
        ...


class SystemClock:
    """The real clock."""

    def now(self) -> datetime:
        """Return the current timezone-aware UTC time."""
        return datetime.now(UTC)


class FixedClock:
    """A clock that advances only when told to. For tests and reproducible fixtures."""

    def __init__(self, start: datetime, step: timedelta = timedelta(seconds=0)) -> None:
        if start.tzinfo is None:
            raise ValueError("FixedClock requires a timezone-aware datetime")
        self._current = start.astimezone(UTC)
        self._step = step

    def now(self) -> datetime:
        """Return the current time, then advance by the configured step."""
        value = self._current
        self._current = self._current + self._step
        return value

    def advance(self, delta: timedelta) -> None:
        """Move the clock forward by ``delta``."""
        self._current = self._current + delta
