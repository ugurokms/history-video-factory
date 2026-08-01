"""TimelineExporter port.

Phase 1 (implemented): CSV and a static HTML edit plan, both rendered from
:class:`~tarih_video_factory.domain.timeline.TimelineEntry` objects.

Phase 2 (SCAFFOLD ONLY): OpenTimelineIO and/or FCP XML, rendered from the *same* objects — no
new intermediate representation is needed.

Phase 3 (SCAFFOLD ONLY): an Adobe Premiere UXP panel that reads the exported manifest directly.
See ``integrations/premiere_uxp/README.md``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, runtime_checkable

from tarih_video_factory.domain.timeline import TimelineEntry

__all__ = ["TimelineExporter", "TimelineFormat"]


class TimelineFormat(StrEnum):
    """Supported and planned interchange formats."""

    CSV = "CSV"
    HTML = "HTML"
    OTIO = "OTIO"
    FCPXML = "FCPXML"


@runtime_checkable
class TimelineExporter(Protocol):
    """Renders an edit timeline in a specific interchange format.

    Exporters are pure renderers: they return text and never touch the filesystem, so that the
    storage adapter remains the single place that performs atomic writes. Every planned format
    (CSV, HTML, OTIO, FCPXML) is text-based, so this signature covers phase 2 unchanged.
    """

    @property
    def format(self) -> TimelineFormat:
        """Return the format this exporter produces."""
        ...

    def render(self, entries: list[TimelineEntry]) -> str:
        """Return the serialised timeline."""
        ...
