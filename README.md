# Tarih Video Factory

Türkçe tarih belgeseli senaryosundan, üretime hazır görsel plana giden deterministik boru hattı.

A deterministic, resumable pipeline that turns a Turkish historical documentary script into a
typed shot manifest, compiled image prompts, generated images, technical QA results, a Turkish
human-review page and a timecoded edit plan for Adobe Premiere Pro.

```
Türkçe senaryo → script segmentleri → shot manifest → prompt derleme
   → görsel üretimi (mock / OpenAI) → teknik QA → Türkçe inceleme sayfası
   → zaman kodlu CSV kurgu planı
```

**Mock mode is the default and requires no API key, no network access and costs nothing.**

---

## Quick start

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv installs the interpreter itself).

```bash
uv sync --all-extras                                                  # create .venv, install deps
uv run tarih-video-factory build reform --text-provider mock --image-provider mock
```

Then open the generated plan:

```
projects/reform/review/edit_plan.html      # kurgu planı (edit plan)
projects/reform/review/review.html         # görsel onay sayfası (approval page)
projects/reform/exports/shot_list.csv      # Premiere için zaman kodlu liste
```

`build` is a convenience wrapper. The individual stages:

```bash
uv run tarih-video-factory init reform
uv run tarih-video-factory ingest reform --script examples/reform/input/script.md
uv run tarih-video-factory plan reform --provider mock
uv run tarih-video-factory compile-prompts reform
uv run tarih-video-factory generate reform --provider mock
uv run tarih-video-factory qa reform
uv run tarih-video-factory review reform
uv run tarih-video-factory import-decisions reform --file projects/reform/review/review_decisions.json
uv run tarih-video-factory export reform
uv run tarih-video-factory status reform
```

Useful flags:

| Flag | Effect |
|------|--------|
| `--force` | Allocate a **new asset version** instead of reusing the cached one. Never overwrites an approved asset. |
| `--dry-run` | Plan and compile prompts, but make no generation calls. |
| `--text-provider` / `--image-provider` | `mock` (default) or `openai`. |
| `--json` | Machine-readable command output. |

## Enabling real OpenAI calls (opt-in, costs money)

```bash
cp .env.example .env
```

```dotenv
OPENAI_API_KEY=sk-...
OPENAI_TEXT_MODEL=gpt-5.1
OPENAI_IMAGE_MODEL=gpt-image-2
OPENAI_ENABLE_IMAGE_GENERATION=true      # second, independent gate for image spend
```

```bash
uv run tarih-video-factory plan reform --provider openai
uv run tarih-video-factory generate reform --provider openai
```

Text planning needs `OPENAI_API_KEY`. Image generation additionally needs
`OPENAI_ENABLE_IMAGE_GENERATION=true`; without it the command refuses to spend money even when
`--provider openai` is passed. Per-run ceilings (`TVF_MAX_IMAGES_PER_RUN`,
`TVF_MAX_IMAGE_COST_USD`) are checked *before* any call is made.

## What the pipeline produces

```
projects/reform/
├── input/script.md                     # ingested source (preserved)
├── config/{channel,characters}.yaml    # channel rules + character registry
├── planning/{script_document,shot_manifest,shot_manifest.schema}.json
├── prompts/compiled_prompts.json       # canonical + provider prompts, hashes
├── research/                           # reserved for archival research
├── assets/
│   ├── originals/S001_v001_mock_original.png
│   ├── delivery/S001_v001_delivery_1920x1080.png
│   └── references/
├── review/{review.html,edit_plan.html,review_decisions.json}
├── exports/{shot_manifest.json,shot_list.csv,qa_report.json}
├── logs/pipeline.jsonl                 # structured run logs
└── project.db                          # SQLite state of record
```

## Architecture in one paragraph

Deterministic Python owns orchestration, naming, state transitions, retries, caching,
persistence, validation, cost limits, timing maths and storage. An LLM is called only for
semantic judgement — shot planning today. The central artifact is a strongly typed
`ShotManifest`; prompts, assets, QA results, review decisions and timeline rows are all
projections of it. Layering is hexagonal: `domain` (pure Pydantic) ← `application` (services) →
`ports` (Protocols) ← `adapters` (OpenAI, mock, filesystem, Pillow, Jinja). Full detail in
[docs/architecture.md](docs/architecture.md) and [ADR-001](docs/decisions/ADR-001-core-architecture.md).

## Configuration

Channel style, composition rules, historical rules, planning cadence and budgets are **data**,
not code — see [docs/channel_configuration.md](docs/channel_configuration.md) and
`examples/reform/config/channel.yaml`. Character identity and period-correct clothing come from
`characters.yaml`. Both files are hashed into every manifest and asset for traceability.

## Development

```bash
make install        # uv sync --all-extras
make test           # uv run pytest
make lint           # uv run ruff check .
make format-check   # uv run ruff format --check .
make typecheck      # uv run mypy src
make check          # all of the above
make demo           # the mock end-to-end run
```

Tests that hit the real OpenAI API are marked `openai` and are deselected by default; they run
only with `TVF_RUN_OPENAI_TESTS=1` **and** credentials. CI (`.github/workflows/ci.yml`) runs
mock-mode tests, lint, format check and type check only.

### Contributor and coding-agent rules

The architectural rules live in one canonical block in [AGENTS.md](AGENTS.md) (read by Codex and
most agents), mirrored verbatim into [CLAUDE.md](CLAUDE.md) (Claude Code) and
[.cursor/rules/architecture.mdc](.cursor/rules/architecture.mdc) (Cursor, `alwaysApply: true`).

Edit the block in `AGENTS.md`, then propagate it:

```bash
uv run python -m tests.tools.sync_agent_rules
```

`tests/unit/test_agent_rules_in_sync.py` fails if the three copies drift apart, so a rule can
never exist in only one of them.

## Known limitations (v0.1)

These are **not implemented** — they exist as ports, documentation and scaffolding only:

- **Archival research.** `ArchiveProvider` is a Protocol with no adapter. Shots planned as
  `ARCHIVE_SEARCH` stay `MANUAL_REPLACEMENT_REQUIRED`; nothing is downloaded or licensed.
- **Map rendering.** `MapRenderer` is a Protocol with no adapter. `MAP_RENDER` shots are never
  routed to an image model — a generative model must not be authoritative for borders, routes or
  labels.
- **Image-to-video.** `VideoProvider` is a Protocol with no adapter. `motion_strategy=AI_VIDEO`
  is recorded as intent; the editor animates stills for now.
- **Multimodal visual QA.** `VisualQA` is a Protocol with no adapter. Only *technical* QA
  (format, dimensions, luminance, duplicates) runs. Nothing checks whether the person in the
  image is actually Martin Luther.
- **Voiceover alignment.** `AudioAlignmentProvider` is a Protocol with no adapter. All timings
  are **estimated** from words-per-minute plus punctuation pauses and are labelled *tahmini*
  everywhere. There is no word-level or sample-level synchronisation.
- **Premiere integration.** Phase 1 only: CSV + HTML. No OpenTimelineIO, no FCP XML, no UXP
  panel — see [integrations/premiere_uxp/README.md](integrations/premiere_uxp/README.md).
- **Reuse-with-crop** is planned and recorded (`reuse_of_shot_id` + crop rectangle) but the
  cropped derivative is not rendered; the editor applies the crop.
- **Review is static.** Approvals round-trip through `review_decisions.json`; there is no
  server, no buttons, no auth.
- **Single user, single machine.** No job queue, no concurrency control beyond SQLite's.
- **The mock planner is heuristic**, not an editorial oracle. It produces a structurally valid,
  deterministic plan for offline development and tests — not a good documentary.

## Licence

Proprietary. Historical reference images and archival material remain subject to their own
licences; `LicenseStatus.UNKNOWN` is never treated as cleared for use.
