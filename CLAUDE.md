# CLAUDE.md

Guidance for Claude Code when working in this repository.

The rules below are mirrored from `AGENTS.md`, which is canonical. Repository-specific detail
that is *not* mirrored — where each rule is enforced, code style, how to add a provider or a
pipeline stage, and the ADR process — lives in [AGENTS.md](AGENTS.md); read it too.

<!-- This block is generated from AGENTS.md. Edit it there, then run:
     uv run python -m tests.tools.sync_agent_rules -->

<!-- BEGIN CANONICAL ARCHITECTURE RULES -->
# Tarih Video Factory — Architectural Rules

This repository implements a deterministic, manifest-driven historical
documentary production pipeline.

## Non-negotiable architecture

- The ShotManifest is the source of truth.
- Prompts are derived artifacts, not the core data model.
- Domain code must not depend on vendor SDKs.
- All vendors must be behind ports and adapters.
- Use typed Pydantic models for all LLM structured outputs.
- Never parse loose Markdown as machine-readable LLM output.
- Use normal Python code for orchestration, retries, state, storage,
  validation, cost limits and timeline calculations.
- Use AI only for bounded semantic decisions.
- All external calls need timeouts and bounded retries.
- Mock mode must work without API keys.
- Tests must not make real paid API calls.
- Preserve Turkish UTF-8 text exactly.
- Do not rewrite narration unless explicitly requested.
- Do not overwrite approved assets.
- All artifacts require provenance and content hashes.
- UNKNOWN archival licenses block automatic approval.
- Historical maps must be deterministic, not authoritative AI generations.
- No secrets in logs or repository files.
- Do not claim deferred integrations are implemented.

## Current milestone

Implement and maintain the 60–90 second vertical slice:

script
→ segmentation
→ shot manifest
→ prompt compilation
→ mock or OpenAI image generation
→ technical QA
→ static Turkish review HTML
→ estimated timecoded CSV

Archive research, xAI video generation, forced audio alignment and Premiere
UXP automation remain future phases unless explicitly assigned.

## Required validation before completing a task

Run:

- uv run pytest
- uv run ruff check .
- uv run ruff format --check .
- uv run mypy src

Report failures accurately.
<!-- END CANONICAL ARCHITECTURE RULES -->
