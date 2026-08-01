"""Timecode conversion.

Non-drop-frame ``HH:MM:SS:FF`` at an integer frame rate. Quantisation to frames happens only
here, at the rendering boundary, so accumulated rounding never shifts the stored millisecond
values.
"""

from __future__ import annotations

import re

__all__ = [
    "TIMECODE_PATTERN",
    "frames_to_timecode",
    "ms_to_frames",
    "ms_to_timecode",
    "timecode_to_ms",
]

TIMECODE_PATTERN = r"^\d{2,}:\d{2}:\d{2}:\d{2}$"
_TIMECODE_RE = re.compile(r"^(?P<h>\d{2,}):(?P<m>\d{2}):(?P<s>\d{2}):(?P<f>\d{2})$")


def ms_to_frames(milliseconds: int, fps: int) -> int:
    """Return the frame index for a millisecond position, rounded to the nearest frame."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    if milliseconds < 0:
        raise ValueError("milliseconds must not be negative")
    return round(milliseconds * fps / 1000.0)


def frames_to_timecode(frames: int, fps: int) -> str:
    """Return ``HH:MM:SS:FF`` for a frame index."""
    if fps <= 0:
        raise ValueError("fps must be positive")
    if frames < 0:
        raise ValueError("frames must not be negative")
    total_seconds, frame = divmod(frames, fps)
    minutes, seconds = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frame:02d}"


def ms_to_timecode(milliseconds: int, fps: int) -> str:
    """Return ``HH:MM:SS:FF`` for a millisecond position."""
    return frames_to_timecode(ms_to_frames(milliseconds, fps), fps)


def timecode_to_ms(timecode: str, fps: int) -> int:
    """Return the millisecond position for a ``HH:MM:SS:FF`` timecode.

    Raises:
        ValueError: when the timecode is malformed or the frame field exceeds ``fps``.
    """
    if fps <= 0:
        raise ValueError("fps must be positive")
    match = _TIMECODE_RE.match(timecode)
    if match is None:
        raise ValueError(f"malformed timecode: {timecode!r}")
    hours, minutes = int(match.group("h")), int(match.group("m"))
    seconds, frame = int(match.group("s")), int(match.group("f"))
    if minutes > 59 or seconds > 59:
        raise ValueError(f"malformed timecode: {timecode!r}")
    if frame >= fps:
        raise ValueError(f"frame {frame} is out of range for {fps} fps")
    total_frames = ((hours * 60 + minutes) * 60 + seconds) * fps + frame
    return round(total_frames * 1000.0 / fps)
