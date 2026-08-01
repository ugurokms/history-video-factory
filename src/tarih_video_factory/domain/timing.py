"""Narration timing estimation.

Pure, deterministic computation over Turkish narration text. It lives in the domain layer so
that planner adapters can reuse it: timing must never be produced by a language model, only by
this code.

Every value it returns is an **estimate**. There is no voiceover alignment in v0.1, and nothing
in the product may present these numbers as measured.
"""

from __future__ import annotations

import re

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel

__all__ = [
    "CLAUSE_PAUSE_MS",
    "PARAGRAPH_PAUSE_MS",
    "SENTENCE_PAUSE_MS",
    "NarrationUnit",
    "estimate_duration_ms",
    "split_sentences",
    "word_count",
]

SENTENCE_PAUSE_MS = 350
CLAUSE_PAUSE_MS = 150
PARAGRAPH_PAUSE_MS = 500

_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*|\d+(?:[.,]\d+)*", re.UNICODE)
_SENTENCE_END_RE = re.compile(r"[.!?…]")
_CLAUSE_RE = re.compile(r"[,;:]")
_PAUSE_MARKER_RE = re.compile(r"\[\[pause:(?P<seconds>\d+(?:\.\d+)?)\]\]", re.IGNORECASE)

# A sentence ends at .!?… followed by whitespace and an opening quote or an uppercase letter.
# Turkish uppercase letters are matched explicitly because ``str.isupper`` alone would also
# split after an abbreviation followed by a proper noun-shaped token.
_SPLIT_RE = re.compile(
    r"(?<=[.!?…])\s+(?=[\"'“«(]?[A-ZÇĞİÖŞÜ])",
    re.UNICODE,
)


class NarrationUnit(DomainModel):
    """One sentence of narration, located exactly in the normalised script."""

    segment_id: str
    text: str = Field(min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    duration_ms: int = Field(gt=0)
    ends_paragraph: bool = False


def word_count(text: str) -> int:
    """Return the number of spoken words, ignoring pause markers and punctuation."""
    return len(_WORD_RE.findall(_PAUSE_MARKER_RE.sub(" ", text)))


def estimate_duration_ms(text: str, *, words_per_minute: int, ends_paragraph: bool = False) -> int:
    """Estimate how long ``text`` takes to narrate, in milliseconds.

    The model is: words at the configured rate, plus a pause per sentence terminator, a shorter
    pause per clause separator, an optional paragraph pause, and any explicit ``[[pause:N]]``
    markers in the script.
    """
    if words_per_minute <= 0:
        raise ValueError("words_per_minute must be positive")

    spoken = _PAUSE_MARKER_RE.sub(" ", text)
    words = word_count(spoken)
    total = words / words_per_minute * 60_000.0
    total += len(_SENTENCE_END_RE.findall(spoken)) * SENTENCE_PAUSE_MS
    total += len(_CLAUSE_RE.findall(spoken)) * CLAUSE_PAUSE_MS
    if ends_paragraph:
        total += PARAGRAPH_PAUSE_MS
    for marker in _PAUSE_MARKER_RE.finditer(text):
        total += float(marker.group("seconds")) * 1000.0

    # A shot must always have a positive duration, even for a one-word sentence.
    return max(round(total), 200)


def split_sentences(text: str, *, offset: int = 0) -> list[tuple[str, int, int]]:
    """Split ``text`` into sentences.

    Args:
        text: The paragraph to split.
        offset: Character offset of ``text`` within the normalised script.

    Returns:
        ``(sentence, char_start, char_end)`` triples with offsets relative to the script, so a
        shot can always be traced back to exact source characters.
    """
    stripped = text.strip()
    if not stripped:
        return []

    pieces: list[tuple[str, int, int]] = []
    cursor = 0
    for part in _SPLIT_RE.split(text):
        if not part.strip():
            cursor += len(part)
            continue
        start = text.index(part, cursor)
        end = start + len(part)
        pieces.append((part.strip(), offset + start, offset + end))
        cursor = end
    return pieces
