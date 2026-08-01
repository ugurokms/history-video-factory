"""Script ingestion: hashing, normalisation, segmentation and offset fidelity."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tarih_video_factory.application.services.script_ingest_service import (
    ScriptIngestService,
    normalize_script_text,
    script_hash,
)
from tarih_video_factory.domain.enums import SegmentKind
from tarih_video_factory.exceptions import ScriptIngestError


def test_normalizes_line_endings_only():
    raw = "Bir satır.\r\nİkinci satır.\rÜçüncü satır.\n"
    assert normalize_script_text(raw) == "Bir satır.\nİkinci satır.\nÜçüncü satır.\n"


def test_strips_bom_but_keeps_content():
    assert normalize_script_text("﻿Çağ").startswith("Ç")


def test_hash_is_sha256_of_normalized_text():
    text = "Reform 1517'de başladı.\n"
    expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert script_hash(text) == expected


def test_hash_is_stable_across_line_ending_styles():
    assert script_hash(normalize_script_text("a\r\nb")) == script_hash(
        normalize_script_text("a\nb")
    )


def test_hash_changes_when_content_changes():
    assert script_hash("Reform.") != script_hash("Reform!")


def test_ingest_preserves_turkish_characters(pipeline, turkish_script: Path):
    context = pipeline.init_project("turkce")
    document = pipeline.ingest(context, turkish_script)

    joined = " ".join(segment.text for segment in document.segments)
    for character in "çğıİöşüÇĞÖŞÜ":
        assert character in joined or character in document.normalized_text


def test_ingest_records_exact_offsets(pipeline, turkish_script: Path):
    context = pipeline.init_project("offsets")
    document = pipeline.ingest(context, turkish_script)

    for segment in document.narration_segments:
        sliced = document.normalized_text[segment.char_start : segment.char_end]
        assert sliced.strip() == segment.text


def test_ingest_builds_sections_and_segments(pipeline, turkish_script: Path):
    context = pipeline.init_project("yapisi")
    document = pipeline.ingest(context, turkish_script)

    assert [s.id for s in document.sections] == ["SEC001"]
    assert document.sections[0].title == "Başlık"
    assert document.segments[0].kind is SegmentKind.HEADING
    assert document.segments[0].heading_level == 1
    assert len(document.narration_segments) == 2
    assert [s.id for s in document.segments] == ["SEG001", "SEG002", "SEG003"]
    assert all(s.section_id == "SEC001" for s in document.segments)


def test_ingest_rejects_empty_script(pipeline, tmp_path: Path):
    empty = tmp_path / "empty.md"
    empty.write_text("   \n\n\t\n", encoding="utf-8")
    context = pipeline.init_project("bos")

    with pytest.raises(ScriptIngestError, match="empty"):
        pipeline.ingest(context, empty)


def test_ingest_rejects_heading_only_script(pipeline, tmp_path: Path):
    path = tmp_path / "headings.md"
    path.write_text("# Sadece başlık\n\n## Alt başlık\n", encoding="utf-8")
    context = pipeline.init_project("basliklar")

    with pytest.raises(ScriptIngestError, match="no narratable paragraphs"):
        pipeline.ingest(context, path)


def test_ingest_rejects_missing_file(pipeline, tmp_path: Path):
    context = pipeline.init_project("yok")
    with pytest.raises(ScriptIngestError, match="not found"):
        pipeline.ingest(context, tmp_path / "does-not-exist.md")


def test_ingest_rejects_non_utf8(pipeline, tmp_path: Path):
    path = tmp_path / "latin.md"
    path.write_bytes("Çağ".encode("iso-8859-9"))
    context = pipeline.init_project("kodlama")

    with pytest.raises(ScriptIngestError, match="UTF-8"):
        pipeline.ingest(context, path)


def test_ingest_preserves_original_text_verbatim(pipeline, tmp_path: Path):
    path = tmp_path / "crlf.md"
    raw = "Birinci paragraf.\r\n\r\nİkinci paragraf.\r\n"
    path.write_bytes(raw.encode("utf-8"))
    context = pipeline.init_project("orijinal")

    document = pipeline.ingest(context, path)
    assert document.original_text == raw
    assert "\r" not in document.normalized_text


def test_nested_sections_track_parents(pipeline, tmp_path: Path):
    path = tmp_path / "nested.md"
    path.write_text(
        "# Üst\n\nBirinci gövde metni burada.\n\n## Alt\n\nİkinci gövde metni burada.\n",
        encoding="utf-8",
    )
    context = pipeline.init_project("ic-ice")
    document = pipeline.ingest(context, path)

    sections = {s.id: s for s in document.sections}
    assert sections["SEC001"].parent_id is None
    assert sections["SEC002"].parent_id == "SEC001"
    # A parent section spans its child rather than ending before it.
    assert sections["SEC001"].char_start < sections["SEC002"].char_start
    assert sections["SEC001"].char_end >= sections["SEC002"].char_end


def test_sibling_sections_do_not_overlap(pipeline, tmp_path: Path):
    path = tmp_path / "siblings.md"
    path.write_text(
        "# Birinci\n\nBirinci gövde metni.\n\n# İkinci\n\nİkinci gövde metni.\n",
        encoding="utf-8",
    )
    context = pipeline.init_project("kardesler")
    document = pipeline.ingest(context, path)

    first, second = document.sections
    assert first.level == second.level == 1
    assert second.parent_id is None
    assert first.char_end <= second.char_start


def test_service_reloads_persisted_document(pipeline, turkish_script: Path):
    context = pipeline.init_project("kalici")
    original = pipeline.ingest(context, turkish_script)

    reloaded = pipeline.ingest_service.load(pipeline.projects.open("kalici"))
    assert reloaded is not None
    assert reloaded.script_hash == original.script_hash
    assert [s.id for s in reloaded.segments] == [s.id for s in original.segments]


def test_parse_is_pure_and_offset_consistent():
    text = "# Başlık\n\nBir cümle.\n\nİki cümle.\n"
    sections, segments = ScriptIngestService._parse(text)

    assert len(sections) == 1
    paragraphs = [s for s in segments if s.kind is SegmentKind.PARAGRAPH]
    assert [text[s.char_start : s.char_end] for s in paragraphs] == ["Bir cümle.", "İki cümle."]
