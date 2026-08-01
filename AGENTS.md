# AGENTS.md — rules for humans and coding agents working in this repository

This is the canonical copy of the architectural rules. The same block is mirrored verbatim into
`CLAUDE.md` (Claude Code) and `.cursor/rules/architecture.mdc` (Cursor), because each tool loads
a different file. **Edit the block here, then run `uv run python -m tests.tools.sync_agent_rules`
to propagate it.** `tests/unit/test_agent_rules_in_sync.py` fails if the three drift apart.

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

---

The rest of this file is repository-specific detail that supports the rules above. It is not
mirrored into the other agent files.

## Where each rule is enforced

| Rule | Enforced by |
|------|-------------|
| Domain code must not depend on vendor SDKs | `tests/unit/test_architecture.py`, `ruff` `TID251` banned-api |
| All vendors behind ports and adapters | `tests/contract/test_port_contracts.py`; only `application/container.py` may name an adapter |
| Typed Pydantic structured outputs | `adapters/openai/text_planner.py` uses `responses.parse(text_format=ShotPlanDraft)` |
| Bounded retries and timeouts | `adapters/openai/client.py::call_with_retry`; SDK `max_retries=0` so retries are not doubled |
| Mock mode without API keys | `Container` defaults; `tests/integration/test_cli.py` asserts it with the environment cleared |
| Tests make no paid calls | `@pytest.mark.openai` is deselected by the default `addopts` |
| Approved assets are never overwritten | `GenerationService._require_not_approved` |
| Provenance and content hashes | `script_hash`, `channel_config_hash`, `character_registry_hash`, `prompt_hash`, `checksum_sha256` on every asset |
| UNKNOWN licences block approval | `domain/enums.py::license_permits_auto_approval`, `AssetSource.may_auto_approve` |
| Maps are never AI-generated | `Shot.is_generatable` excludes `MAP_RENDER`; `GenerationService` reports it deferred |
| No secrets in logs | `logging.py::redact_secrets`, `adapters/openai/client.py::sanitize_provider_error` |

## Code style

- Python 3.12, `src` layout, absolute imports only (relative imports are banned by lint).
- `pathlib.Path`, never string paths. UTC-aware datetimes only (`DTZ` lint rules are on).
- Typed domain data — no bare `dict[str, Any]` for core objects.
- Explicit exception classes from `tarih_video_factory.exceptions`; no bare
  `except Exception` unless re-raising through an application boundary *with* logging.
- No `manager` / `helper` / `utils` grab-bag modules. One module, one responsibility.
- No business logic in `cli.py` — commands parse arguments, call a service, render output.
- `# type: ignore` requires an inline reason.
- Never store or request hidden chain-of-thought. Only concise, user-facing rationales.
- Never silently repair invalid model output: validate → bounded retry → fail clearly.
- Never invent a cost number. If the provider does not report one, record `cost_usd = None`.
- Do not implement a vendor API from memory. Consult current official documentation first.

## Adding a provider

1. Define or reuse a Protocol in `ports/`.
2. Implement it in `adapters/<vendor>/`; the vendor SDK is imported **only** there, lazily.
3. Register it in `application/container.py`.
4. Add a contract test in `tests/contract/`.
5. Add a mock implementation so the pipeline stays runnable offline.

## Adding a pipeline stage

1. Add the state to `WorkflowStatus` and the edge to `ALLOWED_TRANSITIONS` in `domain/enums.py`.
2. Add a service in `application/services/`, taking and returning typed objects.
3. Wire it into `application/pipeline.py` and add a CLI command.
4. Add unit tests for the logic and an integration test through the mock pipeline.

## Architectural decisions

Anything that changes layering, persistence, provider strategy, the manifest schema or the
licensing model needs an ADR in `docs/decisions/`. Follow the ADR-001 format.

## The end-to-end check

Beyond the four required commands, the vertical slice must still run:

```
uv run tarih-video-factory build reform --text-provider mock --image-provider mock
```

Deferred work belongs in "Known limitations" in the README — never described as implemented.
