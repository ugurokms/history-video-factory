"""Propagate the canonical architecture rules into every agent file.

`AGENTS.md` holds the canonical block between the BEGIN/END markers. Claude Code reads
`CLAUDE.md` and Cursor reads `.cursor/rules/architecture.mdc`, and neither can reliably include
another file — so the block is mirrored rather than referenced.

    uv run python -m tests.tools.sync_agent_rules

`tests/unit/test_agent_rules_in_sync.py` fails if the copies drift.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

CANONICAL = REPO_ROOT / "AGENTS.md"
CLAUDE = REPO_ROOT / "CLAUDE.md"
CURSOR = REPO_ROOT / ".cursor" / "rules" / "architecture.mdc"

BEGIN = "<!-- BEGIN CANONICAL ARCHITECTURE RULES -->"
END = "<!-- END CANONICAL ARCHITECTURE RULES -->"

CURSOR_FRONTMATTER = """---
description: Core architecture rules for Tarih Video Factory
alwaysApply: true
---
"""

MIRROR_NOTE = (
    "<!-- This block is generated from AGENTS.md. Edit it there, then run:\n"
    "     uv run python -m tests.tools.sync_agent_rules -->\n"
)

CLAUDE_PREAMBLE = """# CLAUDE.md

Guidance for Claude Code when working in this repository.

The rules below are mirrored from `AGENTS.md`, which is canonical. Repository-specific detail
that is *not* mirrored — where each rule is enforced, code style, how to add a provider or a
pipeline stage, and the ADR process — lives in [AGENTS.md](AGENTS.md); read it too.

"""


def extract_canonical() -> str:
    """Return the canonical rule block from ``AGENTS.md``, markers included."""
    text = CANONICAL.read_text(encoding="utf-8")
    try:
        start = text.index(BEGIN)
        end = text.index(END) + len(END)
    except ValueError as exc:  # pragma: no cover - only if AGENTS.md is edited badly
        raise SystemExit(
            f"{CANONICAL} is missing the {BEGIN} / {END} markers around the rule block"
        ) from exc
    return text[start:end].strip() + "\n"


def render_claude(block: str) -> str:
    """Return the full contents of ``CLAUDE.md``."""
    return CLAUDE_PREAMBLE + MIRROR_NOTE + "\n" + block


def render_cursor(block: str) -> str:
    """Return the full contents of the Cursor rule file."""
    return CURSOR_FRONTMATTER + "\n" + MIRROR_NOTE + "\n" + block


def main() -> None:
    """Write both mirrors from the canonical block."""
    block = extract_canonical()
    for path, content in ((CLAUDE, render_claude(block)), (CURSOR, render_cursor(block))):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
