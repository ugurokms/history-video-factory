# Execution Report — v0.1 vertical slice

Date: 2026-08-01 · Status: **accepted** against all 17 criteria in the brief.

## 1. Architecture summary

A **deterministic Python pipeline with bounded AI decision points**. There is no autonomous
agent. Ordinary code owns workflow ordering, file naming, state transitions, retries, caching,
persistence, validation, cost limits, licensing status, timeline maths, storage and error
handling. An LLM is called only where semantic judgement is required — shot planning today.

The central artifact is a strongly typed **`ShotManifest`**, not a list of prompts. Every
prompt, image, QA result, review decision and timeline row is a projection of a `Shot`.

Layering is hexagonal with a mechanically enforced dependency rule
(`tests/unit/test_architecture.py` plus a `ruff` banned-api rule):

```
domain (pure Pydantic, no I/O)
   ↑                    ↑
application (services, orchestration) → ports (Protocols) ← adapters (openai, mock, fs, Pillow, Jinja)
   ↓
db (SQLAlchemy 2 + Alembic) · exporters (JSON, CSV, HTML)
```

`application/container.py` is the single composition root and the only module in `application`
permitted to name a concrete adapter. `adapters/openai/client.py` is the only module that
imports the OpenAI SDK, and it does so lazily.

Three hashes drive determinism and caching: `script_hash`, `config_hash` (channel YAML +
character registry) and `prompt_hash`. Same inputs ⇒ same plan, same prompts, no regeneration.

## 2. Implemented

| Capability | Notes |
|---|---|
| Project lifecycle | Per-project workspace + SQLite DB, migrated by Alembic on open; validated state machine |
| Turkish script ingestion | UTF-8 only, byte-preserving, SHA-256, sections/segments with exact character offsets, empty/heading-only/non-UTF-8 rejected |
| Shot planning | `MockTextPlanner` (default, deterministic, offline) and `OpenAITextPlanner` (Responses API, strict structured output, bounded retry then hard fail) |
| Plan verification | Narration must be a real slice of the ingested script; segment ids, character ids and character lifetimes checked independently of the planner |
| Prompt compilation | Deterministic, template- and configuration-driven; canonical + provider prompt, negative constraints, reference paths, prompt version, SHA-256 hash |
| Character registry | Period variants by scene year, age derived from the date, prohibited traits merged into negatives, unapproved references force human sign-off |
| Image generation | `MockImageProvider` (default) and `OpenAIImageProvider` (double-gated); versioned filenames, delivery derivative with recorded crop/letterbox transformation |
| Idempotency | Prompt-hash cache; `--force` allocates a new version and never overwrites an approved asset |
| Durability | Atomic writes; an asset reaches `READY` only after the delivery file is re-read successfully |
| Technical QA | 10 checks per asset incl. black/blank detection and duplicate checksums; persisted `QAResult` per check |
| Human review | Self-contained Turkish `review.html` (inline CSS, data-URI thumbnails, zero JavaScript) + validated `review_decisions.json` round trip |
| Export | `shot_manifest.json`, `shot_list.csv` (UTF-8 BOM, 25 fps timecode), `edit_plan.html`, `compiled_prompts.json`, `qa_report.json` |
| Cost control | Pre-call ceilings, dry-run mode, `UsageRecord` with cost `None` when unknown |
| Observability | structlog JSON to `logs/pipeline.jsonl`, run ids, per-stage context, secret redaction |
| CLI | 11 commands, mock defaults, bilingual output, non-zero exit on failure |

## 3. Intentionally deferred — ports and documentation only

Nothing below is implemented; each is a real Protocol with a documented contract and no adapter.

- **`ArchiveProvider`** — archival research. `ARCHIVE_SEARCH` shots stay
  `MANUAL_REPLACEMENT_REQUIRED`; nothing is searched, downloaded or licensed.
- **`MapRenderer`** — deterministic maps. `MAP_RENDER` shots are never routed to an image model.
- **`VideoProvider`** — image-to-video. `motion_strategy=AI_VIDEO` is recorded as intent only.
- **`VisualQA`** — multimodal historical review. Only *technical* QA runs; nothing checks whether
  the person in the image is actually Martin Luther.
- **`AudioAlignmentProvider`** — voiceover alignment. All timings are estimated and labelled
  *tahmini*. No word-level or sample-level synchronisation exists.
- **Premiere phases 2–3** — OTIO/FCPXML and the UXP panel. See
  `integrations/premiere_uxp/README.md`.
- **Reuse-with-crop rendering** — the crop rectangle is planned and exported; the cropped
  derivative is not rendered.

## 4. Commands

```bash
uv sync --all-extras                 # create .venv (Python 3.12) and install everything
uv run pytest                        # 363 passed, 2 deselected
uv run ruff check .                  # All checks passed!
uv run ruff format --check .         # 95 files already formatted
uv run mypy src                      # Success: no issues found in 69 source files

uv run tarih-video-factory build reform --text-provider mock --image-provider mock
```

## 5. Generated output

```
projects/reform/
├── planning/{script_document,shot_manifest,shot_manifest.schema}.json
├── prompts/compiled_prompts.json
├── assets/originals/S001_v001_mock_original.png          (7 files)
├── assets/delivery/S001_v001_delivery_1920x1080.png      (7 files)
├── review/{review.html, edit_plan.html, review_decisions.json}
├── exports/{shot_manifest.json, shot_list.csv, qa_report.json}
├── logs/pipeline.jsonl
└── project.db
```

Open `projects/reform/review/edit_plan.html`.

## 6. Result of the demonstration run

10 shots · 68.8 s estimated · 7 generated · 3 deferred · QA **PASS** (64 checks, 0 failures).

The Reform plan demonstrates every case the brief asked for: an archival-document
recommendation (S003), a Martin Luther character shot with the 1517 Augustinian variant (S005),
a crowd scene (S002), a printing-press scene with the single AI-video recommendation (S007), a
map recommendation (S008) and a reuse-with-crop of S005 (S009).

Re-running produces `Üretilen: 0 · Önbellek: 7`. `--force` adds `_v002_` files and leaves every
`_v001_` file byte-identical.

## 7. Known risks

| Risk | Standing |
|---|---|
| The mock planner is a keyword heuristic, not an editorial oracle | Accepted. It exists for offline development and tests; it produces a structurally valid plan, not a good documentary. |
| The OpenAI adapter has never run against the live API | It was written against current official documentation (Responses API `responses.parse` with `text_format`; `images.generate`/`images.edit` returning `b64_json`) and is covered by stub-client tests, but no live call has been made. Verify before first paid use. |
| Estimated timing will drift from the recorded voiceover | By design in v0.1; every surface labels it *tahmini*. `AudioAlignmentProvider` is reserved. |
| Turkish place detection in the mock planner is heuristic | It skips sentence-initial capitalisation and character names, which fixed the obvious failures, but it will still mislabel unusual prose. Only affects the mock planner's `setting` field. |
| Character reference images are not shipped | Paths are recorded; a real provider raises a clear error if a file is missing. Mock mode never opens them. |
| Single-writer assumption | SQLite per project, no locking beyond SQLite's. Concurrent runs against one project are not supported. |
| Prompt-version churn | Bumping `CURRENT_PROMPT_VERSION` invalidates every cached asset by design. That is correct but expensive; change it deliberately. |

## 8. Environment note

This machine had neither `uv` nor `git` on `PATH`. `uv 0.12.1` was installed via
`python -m pip install uv` and used to provision Python 3.12.13 into `.venv`. **Git is absent**,
so `git init`, the initial commit and `pre-commit install` were not run; `.gitignore` and
`.pre-commit-config.yaml` are in place and ready.
