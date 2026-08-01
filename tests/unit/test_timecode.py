"""Timecode conversion."""

from __future__ import annotations

import pytest

from tarih_video_factory.domain.timecode import (
    frames_to_timecode,
    ms_to_frames,
    ms_to_timecode,
    timecode_to_ms,
)


@pytest.mark.parametrize(
    ("milliseconds", "fps", "expected"),
    [
        (0, 25, "00:00:00:00"),
        (40, 25, "00:00:00:01"),
        (1000, 25, "00:00:01:00"),
        (1480, 25, "00:00:01:12"),  # 37 frames exactly
        (60_000, 25, "00:01:00:00"),
        (3_600_000, 25, "01:00:00:00"),
        (3_661_000, 25, "01:01:01:00"),
        (1000, 30, "00:00:01:00"),
        (0, 24, "00:00:00:00"),
    ],
)
def test_ms_to_timecode(milliseconds: int, fps: int, expected: str):
    assert ms_to_timecode(milliseconds, fps) == expected


def test_frames_round_to_nearest():
    # 19 ms is under half a frame at 25 fps (40 ms), 21 ms is over.
    assert ms_to_frames(19, 25) == 0
    assert ms_to_frames(21, 25) == 1


def test_round_trip_is_lossless_on_frame_boundaries():
    for frames in (0, 1, 24, 25, 1499, 90_000):
        timecode = frames_to_timecode(frames, 25)
        assert timecode_to_ms(timecode, 25) == round(frames * 1000 / 25)


def test_hours_are_not_truncated():
    assert ms_to_timecode(100 * 3_600_000, 25) == "100:00:00:00"


def test_timecode_to_ms_parses():
    assert timecode_to_ms("00:00:01:12", 25) == 1480


@pytest.mark.parametrize("bad", ["", "1:2:3:4", "00:00:00", "aa:bb:cc:dd", "00:60:00:00"])
def test_malformed_timecode_rejected(bad: str):
    with pytest.raises(ValueError, match="timecode"):
        timecode_to_ms(bad, 25)


def test_frame_out_of_range_rejected():
    with pytest.raises(ValueError, match="out of range"):
        timecode_to_ms("00:00:00:25", 25)


@pytest.mark.parametrize("fps", [0, -1])
def test_non_positive_fps_rejected(fps: int):
    with pytest.raises(ValueError, match="fps"):
        ms_to_timecode(1000, fps)


def test_negative_milliseconds_rejected():
    with pytest.raises(ValueError, match="negative"):
        ms_to_timecode(-1, 25)
