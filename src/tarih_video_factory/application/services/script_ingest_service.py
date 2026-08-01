"""Script ingestion.

The author's text is never rewritten. Ingestion normalises line endings, hashes the result and
records structure as offsets into that normalised text, so every downstream artifact can be
traced back to exact characters of the source script. No language model is involved.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from tarih_video_factory.application.context import ProjectContext
from tarih_video_factory.db.repositories import ScriptRepository
from tarih_video_factory.db.session import session_scope
from tarih_video_factory.domain.enums import SegmentKind
from tarih_video_factory.domain.script import ScriptDocument, ScriptSection, ScriptSegment
from tarih_video_factory.domain.timing import word_count
from tarih_video_factory.exceptions import ScriptIngestError
from tarih_video_factory.exporters.manifest_exporter import render_script_document
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.clock import Clock
from tarih_video_factory.ports.storage import Storage

__all__ = ["ScriptIngestService", "normalize_script_text", "script_hash"]

_log = get_logger(__name__)

_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>\S.*?)\s*$")
_BOM = "﻿"


def normalize_script_text(raw: str) -> str:
    """Normalise line endings and strip a leading BOM. Nothing else is changed."""
    text = raw.removeprefix(_BOM)
    return text.replace("\r\n", "\n").replace("\r", "\n")


def script_hash(normalized_text: str) -> str:
    """Return the SHA-256 of the normalised script text."""
    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


class ScriptIngestService:
    """Reads, validates, segments and persists a Turkish script."""

    def __init__(self, storage: Storage, clock: Clock) -> None:
        self._storage = storage
        self._clock = clock

    def ingest(self, context: ProjectContext, script_path: Path) -> ScriptDocument:
        """Ingest a UTF-8 Markdown or plain-text script.

        Raises:
            ScriptIngestError: when the file is missing, is not UTF-8, or has no narratable text.
        """
        raw = self._read(script_path)
        normalized = normalize_script_text(raw)
        if not normalized.strip():
            raise ScriptIngestError(f"the script is empty: {script_path}")

        sections, segments = self._parse(normalized)
        paragraphs = [s for s in segments if s.kind is SegmentKind.PARAGRAPH]
        if not paragraphs:
            raise ScriptIngestError(
                f"the script contains headings but no narratable paragraphs: {script_path}"
            )

        document = ScriptDocument(
            project_id=context.project.id,
            source_path=script_path.as_posix(),
            language=context.channel.channel.language,
            original_text=raw,
            normalized_text=normalized,
            script_hash=script_hash(normalized),
            sections=sections,
            segments=segments,
            word_count=sum(word_count(s.text) for s in paragraphs),
            char_count=len(normalized),
            ingested_at=self._clock.now(),
        ).revalidate()

        # Keep the source next to the project so the workspace is self-describing.
        preserved = context.layout.input_dir / script_path.name
        if preserved.resolve() != script_path.resolve():
            self._storage.write_text(preserved, raw)
        self._storage.write_text(
            context.layout.planning_dir / "script_document.json",
            render_script_document(document),
        )

        with session_scope(context.engine) as session:
            ScriptRepository(session).save(document)

        _log.info(
            "script.ingested",
            project_id=context.project.id,
            script_hash=document.script_hash,
            segments=len(document.segments),
            sections=len(document.sections),
            words=document.word_count,
        )
        return document

    def load(self, context: ProjectContext) -> ScriptDocument | None:
        """Return the most recently ingested document, or ``None``."""
        with session_scope(context.engine) as session:
            return ScriptRepository(session).get_latest(context.project.id)

    # -- parsing -------------------------------------------------------------------------------

    @staticmethod
    def _read(script_path: Path) -> str:
        if not script_path.is_file():
            raise ScriptIngestError(f"script not found: {script_path}")
        try:
            data = script_path.read_bytes()
        except OSError as exc:
            raise ScriptIngestError(f"script could not be read: {script_path} ({exc})") from exc
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ScriptIngestError(
                f"script is not valid UTF-8: {script_path}. Re-export it as UTF-8 so Turkish "
                f"characters survive ingestion. ({exc.reason} at byte {exc.start})"
            ) from exc

    @staticmethod
    def _parse(text: str) -> tuple[list[ScriptSection], list[ScriptSegment]]:
        """Split the normalised text into sections and offset-preserving segments."""
        sections: list[ScriptSection] = []
        segments: list[ScriptSegment] = []
        open_sections: list[ScriptSection] = []

        offset = 0
        paragraph_lines: list[tuple[str, int, int]] = []

        def flush_paragraph() -> None:
            nonlocal paragraph_lines
            if not paragraph_lines:
                return
            start = paragraph_lines[0][1]
            end = paragraph_lines[-1][2]
            body = text[start:end].strip()
            if body:
                segments.append(
                    ScriptSegment(
                        id=f"SEG{len(segments) + 1:03d}",
                        section_id=open_sections[-1].id if open_sections else None,
                        order=len(segments) + 1,
                        kind=SegmentKind.PARAGRAPH,
                        text=body,
                        char_start=start,
                        char_end=end,
                        word_count=word_count(body),
                    )
                )
                if open_sections:
                    open_sections[-1].segment_ids.append(segments[-1].id)
            paragraph_lines = []

        for line in text.split("\n"):
            line_start = offset
            line_end = offset + len(line)
            offset = line_end + 1  # account for the newline separator

            stripped = line.strip()
            if not stripped:
                flush_paragraph()
                continue

            heading = _HEADING_RE.match(line)
            if heading is None:
                paragraph_lines.append((line, line_start, line_end))
                continue

            flush_paragraph()
            level = len(heading.group("hashes"))
            while open_sections and open_sections[-1].level >= level:
                closed = open_sections.pop()
                closed.char_end = line_start

            section = ScriptSection(
                id=f"SEC{len(sections) + 1:03d}",
                title=heading.group("title"),
                level=level,
                order=len(sections) + 1,
                parent_id=open_sections[-1].id if open_sections else None,
                char_start=line_start,
                char_end=len(text),
            )
            sections.append(section)
            open_sections.append(section)

            segments.append(
                ScriptSegment(
                    id=f"SEG{len(segments) + 1:03d}",
                    section_id=section.id,
                    order=len(segments) + 1,
                    kind=SegmentKind.HEADING,
                    text=heading.group("title"),
                    char_start=line_start,
                    char_end=line_end,
                    word_count=word_count(heading.group("title")),
                    heading_level=level,
                )
            )
            section.segment_ids.append(segments[-1].id)

        flush_paragraph()
        return sections, segments
