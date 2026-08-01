"""Timecoded CSV export for the editor.

Written with a UTF-8 BOM so that Excel on Windows opens Turkish characters correctly, and with
CRLF line endings as the CSV standard specifies.
"""

from __future__ import annotations

import csv
import io

from tarih_video_factory.domain.timeline import TimelineEntry
from tarih_video_factory.ports.timeline_exporter import TimelineFormat

__all__ = ["CSV_COLUMNS", "CsvTimelineExporter"]

CSV_COLUMNS: tuple[str, ...] = (
    "shot_id",
    "sequence_number",
    "start_timecode",
    "end_timecode",
    "duration_seconds",
    "fps",
    "timing_is_estimated",
    "script_segment_ids",
    "narration_text",
    "asset_type",
    "source_strategy",
    "asset_path",
    "visual_purpose",
    "motion_strategy",
    "transition_in",
    "transition_out",
    "approval_status",
    "qa_status",
)


class CsvTimelineExporter:
    """Renders a timeline as CSV."""

    @property
    def format(self) -> TimelineFormat:
        """Return the produced format."""
        return TimelineFormat.CSV

    def render(self, entries: list[TimelineEntry]) -> str:
        """Return the CSV document, including a UTF-8 BOM."""
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(
            buffer, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
        )
        writer.writeheader()
        for entry in sorted(entries, key=lambda item: item.sequence_number):
            writer.writerow(
                {
                    "shot_id": entry.shot_id,
                    "sequence_number": entry.sequence_number,
                    "start_timecode": entry.start_timecode,
                    "end_timecode": entry.end_timecode,
                    "duration_seconds": f"{entry.duration_seconds:.3f}",
                    "fps": entry.fps,
                    "timing_is_estimated": "true" if entry.timing_is_estimated else "false",
                    "script_segment_ids": " ".join(entry.script_segment_ids),
                    "narration_text": entry.narration_text,
                    "asset_type": entry.asset_type.value,
                    "source_strategy": entry.source_strategy.value,
                    "asset_path": entry.asset_path or "",
                    "visual_purpose": entry.visual_purpose,
                    "motion_strategy": entry.motion_strategy.value,
                    "transition_in": entry.transition_in.value,
                    "transition_out": entry.transition_out.value,
                    "approval_status": entry.approval_status.value,
                    "qa_status": entry.qa_status.value,
                }
            )
        return "﻿" + buffer.getvalue()
