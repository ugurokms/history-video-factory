"""AudioAlignmentProvider port — SCAFFOLD ONLY. No adapter implements this in v0.1.

Every timing in v0.1 is **estimated** from words-per-minute plus punctuation and paragraph
pauses. There is no word-level or sample-level synchronisation, and nothing in the product may
claim otherwise.

Intended future behaviour:

* Transcribe the recorded Turkish voiceover, then force-align the transcript against the
  ingested script text (which the pipeline already stores with exact character offsets).
* Return one :class:`WordTiming` per script word, letting the export stage replace estimated
  shot boundaries with measured ones.
* Report an alignment confidence; a low-confidence region must surface for human checking
  rather than silently shifting the edit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["AlignmentRequest", "AlignmentResult", "AudioAlignmentProvider", "WordTiming"]


class AlignmentRequest(DomainModel):
    """A forced-alignment call."""

    audio_path: Path
    script_text: str = Field(min_length=1)
    language: str = "tr"


class WordTiming(DomainModel):
    """One word located in the recorded audio and in the source script."""

    word: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    script_char_start: int = Field(ge=0)
    script_char_end: int = Field(gt=0)
    confidence: float = Field(ge=0.0, le=1.0)


class AlignmentResult(DomainModel):
    """Measured timings for the whole narration."""

    words: list[WordTiming] = Field(default_factory=list)
    total_duration_ms: int = Field(ge=0)
    mean_confidence: float = Field(ge=0.0, le=1.0)
    low_confidence_spans: list[tuple[int, int]] = Field(
        default_factory=list, description="Character ranges a human should verify."
    )


@runtime_checkable
class AudioAlignmentProvider(Protocol):
    """Aligns a recorded voiceover to the script. Not implemented in v0.1."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def align(self, request: AlignmentRequest) -> AlignmentResult:
        """Return measured word timings for the narration."""
        ...
