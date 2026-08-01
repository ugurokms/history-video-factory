"""HTML rendering for the edit plan.

Wraps a :class:`~tarih_video_factory.ports.review_renderer.ReviewRenderer` behind the
:class:`~tarih_video_factory.ports.timeline_exporter.TimelineExporter` protocol, so CSV and HTML
are interchangeable at the call site.
"""

from __future__ import annotations

from tarih_video_factory.domain.timeline import TimelineEntry
from tarih_video_factory.ports.review_renderer import EditPlanModel, ReviewRenderer
from tarih_video_factory.ports.timeline_exporter import TimelineFormat

__all__ = ["HtmlEditPlanExporter"]


class HtmlEditPlanExporter:
    """Renders a timeline as a self-contained HTML edit plan."""

    def __init__(self, model: EditPlanModel, renderer: ReviewRenderer) -> None:
        self._model = model
        self._renderer = renderer

    @property
    def format(self) -> TimelineFormat:
        """Return the produced format."""
        return TimelineFormat.HTML

    def render(self, entries: list[TimelineEntry]) -> str:
        """Return the edit plan page for ``entries``."""
        model = self._model.model_copy(
            update={"entries": sorted(entries, key=lambda item: item.sequence_number)}
        )
        return self._renderer.render_edit_plan(model)
