"""The three agent rule files must not drift apart.

Claude Code reads `CLAUDE.md`, Codex and most other agents read `AGENTS.md`, and Cursor reads
`.cursor/rules/architecture.mdc`. A rule that exists in only one of them is a rule that some
contributor never sees, so the copies are checked mechanically.
"""

from __future__ import annotations

import pytest

from tests.tools.sync_agent_rules import (
    BEGIN,
    CANONICAL,
    CLAUDE,
    CURSOR,
    CURSOR_FRONTMATTER,
    END,
    extract_canonical,
    render_claude,
    render_cursor,
)

REGENERATE = "uv run python -m tests.tools.sync_agent_rules"


def test_every_agent_file_exists():
    for path in (CANONICAL, CLAUDE, CURSOR):
        assert path.is_file(), f"missing {path.name}"


def test_canonical_block_is_delimited():
    text = CANONICAL.read_text(encoding="utf-8")
    assert text.count(BEGIN) == 1
    assert text.count(END) == 1
    assert text.index(BEGIN) < text.index(END)


@pytest.mark.parametrize(
    ("path", "renderer"),
    [(CLAUDE, render_claude), (CURSOR, render_cursor)],
    ids=lambda value: getattr(value, "name", ""),
)
def test_mirror_matches_the_canonical_block(path, renderer):
    expected = renderer(extract_canonical())
    actual = path.read_text(encoding="utf-8")
    assert actual == expected, f"{path.name} is out of date — regenerate with: {REGENERATE}"


def test_cursor_file_keeps_its_frontmatter():
    text = CURSOR.read_text(encoding="utf-8")
    assert text.startswith(CURSOR_FRONTMATTER)
    assert "alwaysApply: true" in text


def test_the_rules_actually_say_the_important_things():
    """A guard against someone quietly deleting a load-bearing rule."""
    block = extract_canonical()
    for phrase in (
        "The ShotManifest is the source of truth.",
        "Domain code must not depend on vendor SDKs.",
        "Tests must not make real paid API calls.",
        "Mock mode must work without API keys.",
        "UNKNOWN archival licenses block automatic approval.",
        "Historical maps must be deterministic",
        "Do not overwrite approved assets.",
        "Do not claim deferred integrations are implemented.",
        "Preserve Turkish UTF-8 text exactly.",
    ):
        assert phrase in block, f"missing rule: {phrase}"


def test_the_required_validation_commands_are_listed():
    block = extract_canonical()
    for command in (
        "uv run pytest",
        "uv run ruff check .",
        "uv run ruff format --check .",
        "uv run mypy src",
    ):
        assert command in block, f"missing validation command: {command}"
