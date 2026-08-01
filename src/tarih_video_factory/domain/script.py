"""Ingested script structures.

The ingest stage never rewrites the author's text. It normalises line endings, hashes the
result, and records structure as *offsets into the normalised text* so that any downstream
artifact can be traced back to exact characters of the source script.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, RevalidatingModel, utc_now
from tarih_video_factory.domain.enums import SegmentKind

__all__ = ["SEGMENT_ID_PATTERN", "ScriptDocument", "ScriptSection", "ScriptSegment"]

SEGMENT_ID_PATTERN = r"^SEG\d{3,}$"
SECTION_ID_PATTERN = r"^SEC\d{3,}$"


class ScriptSegment(DomainModel):
    """A single paragraph or heading, with exact offsets into the normalised script."""

    id: str = Field(pattern=SEGMENT_ID_PATTERN, description="Stable id such as SEG001.")
    section_id: str | None = Field(default=None, pattern=SECTION_ID_PATTERN)
    order: int = Field(ge=1, description="1-based position in document order.")
    kind: SegmentKind
    text: str = Field(min_length=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    word_count: int = Field(ge=0)
    heading_level: int | None = Field(default=None, ge=1, le=6)

    @model_validator(mode="after")
    def _check_offsets(self) -> ScriptSegment:
        if self.char_end <= self.char_start:
            raise ValueError(f"{self.id}: char_end must be greater than char_start")
        if self.kind is SegmentKind.HEADING and self.heading_level is None:
            raise ValueError(f"{self.id}: heading segments require heading_level")
        if self.kind is SegmentKind.PARAGRAPH and self.heading_level is not None:
            raise ValueError(f"{self.id}: paragraph segments must not carry heading_level")
        return self


class ScriptSection(DomainModel):
    """A heading and the segments beneath it, preserving hierarchy."""

    id: str = Field(pattern=SECTION_ID_PATTERN)
    title: str
    level: int = Field(ge=1, le=6)
    order: int = Field(ge=1)
    parent_id: str | None = Field(default=None, pattern=SECTION_ID_PATTERN)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    segment_ids: list[str] = Field(default_factory=list)


class ScriptDocument(RevalidatingModel):
    """The ingested script: original bytes, normalised text, hash and structure."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    source_path: str | None = None
    language: str = "tr"
    encoding: str = "utf-8"
    original_text: str = Field(min_length=1)
    normalized_text: str = Field(min_length=1)
    script_hash: str = Field(pattern=r"^[0-9a-f]{64}$", description="SHA-256 of normalized_text.")
    sections: list[ScriptSection] = Field(default_factory=list)
    segments: list[ScriptSegment] = Field(min_length=1)
    word_count: int = Field(ge=1)
    char_count: int = Field(ge=1)
    ingested_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_structure(self) -> ScriptDocument:
        seen: set[str] = set()
        for segment in self.segments:
            if segment.id in seen:
                raise ValueError(f"duplicate segment id: {segment.id}")
            seen.add(segment.id)
            if segment.char_end > len(self.normalized_text):
                raise ValueError(f"{segment.id}: offsets exceed the normalised script length")
        known_sections = {section.id for section in self.sections}
        for segment in self.segments:
            if segment.section_id is not None and segment.section_id not in known_sections:
                raise ValueError(f"{segment.id}: references unknown section {segment.section_id}")
        return self

    def segment_by_id(self, segment_id: str) -> ScriptSegment | None:
        """Return the segment with ``segment_id``, or ``None`` when it does not exist."""
        return next((s for s in self.segments if s.id == segment_id), None)

    def slice_text(self, char_start: int, char_end: int) -> str:
        """Return the normalised-script slice for the given offsets."""
        return self.normalized_text[char_start:char_end]

    @property
    def narration_segments(self) -> list[ScriptSegment]:
        """Return only spoken paragraphs; headings are structure, not narration."""
        return [s for s in self.segments if s.kind is SegmentKind.PARAGRAPH]
