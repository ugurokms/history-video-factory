# Tarih Video Factory — Architecture

## 1. Shape of the system

A **deterministic Python pipeline with bounded AI decision points**. There is no autonomous
agent. Orchestration, ordering, naming, retries, caching, persistence, validation, cost limits
and timeline maths are ordinary code. The LLM is called only where semantic judgement is
required: script → shot planning today; visual QA and archival research later.

```
              ┌────────────────────── CLI (Typer) ──────────────────────┐
              │  init ingest plan compile-prompts generate qa review    │
              │  import-decisions export build status                   │
              └───────────────────────────┬─────────────────────────────┘
                                          │  (no business logic here)
                            ┌─────────────▼──────────────┐
                            │  application/pipeline.py   │  run IDs, stage ordering,
                            │  application/services/*    │  state transitions, budgets
                            └─────┬───────────────┬──────┘
                                  │               │
             ┌────────────────────▼───┐      ┌────▼──────────────────────┐
             │ domain/*  (Pydantic v2)│      │ ports/*  (Protocols)      │
             │ pure, vendor-free      │      │ TextPlanner, ImageProvider│
             │ Shot, ShotManifest, …  │      │ Storage, Clock, VisualQA, │
             └────────────────────────┘      │ Archive, Video, Map, Audio│
                                             └────┬──────────────────────┘
                                                  │  implemented by
                     ┌────────────────────────────▼─────────────────────────────┐
                     │ adapters/  mock · openai · local_storage · pillow_qa ·   │
                     │            static_review                                 │
                     └────────────────────────────┬─────────────────────────────┘
                                                  │
                    ┌─────────────────────────────▼──────────────────────────┐
                    │ db/ (SQLAlchemy 2 + Alembic, SQLite → PostgreSQL)      │
                    │ exporters/ (manifest JSON, CSV, HTML)                  │
                    └────────────────────────────────────────────────────────┘
```

**Dependency rule:** `domain` imports nothing from `application`, `ports`, `adapters` or `db`.
`application` imports `domain` and `ports` — never `adapters`. Adapters are selected in a single
composition root (`application/container.py`) and injected. This is enforced by a lint rule
(`ruff` `flake8-tidy-imports` banned-api) and by an architecture test.

## 2. Layers

### 2.1 `domain/`
Pure Pydantic v2 models and enums. No I/O, no vendor SDKs, no database. `ShotManifest` is the
central artifact — every prompt, asset, QA result, review decision and timeline entry is derived
from or linked to it. Models are `model_config = ConfigDict(frozen=...)` where mutation would be
a bug, and use `UUID` for internal identity plus human-readable `S001`-style display IDs.

### 2.2 `ports/`
`typing.Protocol` definitions with `@runtime_checkable` where contract tests need it. Ports are
the *only* thing application services know about the outside world:

| Port | Status | Purpose |
|------|--------|---------|
| `TextPlanner` | implemented | script + config → `ShotManifest` |
| `ImageProvider` | implemented | compiled prompt → image bytes + provenance |
| `Storage` | implemented | project tree, atomic writes, versioned asset paths |
| `Clock` | implemented | injectable UTC time (deterministic tests) |
| `VisualQA` | scaffold | future multimodal historical QA |
| `ArchiveProvider` | scaffold | future institutional archive search |
| `VideoProvider` | scaffold | future image-to-video |
| `MapRenderer` | scaffold | future deterministic map rendering |
| `AudioAlignmentProvider` | scaffold | future forced alignment |
| `TimelineExporter` | scaffold | future OTIO/FCPXML/Premiere |

Scaffold ports are real Protocols with docstrings describing the intended contract, plus a
`NotImplementedAdapter` where a call site would otherwise be ambiguous. They are not wired into
the pipeline.

### 2.3 `application/`
Stateless services, each owning one stage:

| Service | Responsibility |
|---------|----------------|
| `ProjectService` | create/load project, validated state transitions |
| `ScriptIngestService` | normalise, hash, section/segment, persist |
| `ShotPlanningService` | call `TextPlanner`, validate plan against script, assign timing |
| `PromptCompilationService` | channel + character + shot → canonical/provider prompt + hash |
| `GenerationService` | route by `SourceStrategy`, budget checks, versioning, idempotency |
| `QAService` | technical checks per asset, persist `QAResult`s, roll up to shot |
| `ReviewService` | render review page, emit/import `review_decisions.json` |
| `ExportService` | manifest JSON, CSV, edit plan HTML |

`pipeline.py` composes them, owns the run ID, and records a `PipelineRun` row per invocation.

### 2.4 `adapters/`
Vendor and infrastructure code. `adapters/openai/client.py` is the only module that imports the
OpenAI SDK; it is imported lazily so mock mode never requires the package to be configured.

### 2.5 `db/`
SQLAlchemy 2 declarative models mirroring the domain, plus repositories. Repositories take a
`Session` and expose intention-revealing methods (`upsert_shot`, `list_assets_for_shot`) rather
than leaking queries. Types are PostgreSQL-compatible: `String(36)` for UUIDs, `DateTime(timezone=True)`,
`JSON` for structured payloads, no SQLite-specific constructs.

## 3. The central artifact

```
ScriptDocument ──1:N── ScriptSection ──1:N── ScriptSegment
                                                  │  (IDs + char offsets)
                                                  ▼
                                            ShotManifest
                                                  │ 1:N
                                                  ▼
                                                Shot ──1:N── Asset ──1:N── QAResult
                                                  │             │
                                                  │             └── AssetSource (provenance)
                                                  ├── CompiledPrompt (hash, version)
                                                  ├── ReviewDecision
                                                  └── TimelineEntry
```

Nothing downstream may exist without a `Shot`. A CSV row, an HTML card, an image file and a
future Premiere clip are all projections of the same `Shot`.

## 4. Determinism and idempotency

Three hashes drive caching:

- `script_hash` — SHA-256 of the normalised script text.
- `config_hash` — SHA-256 of canonicalised channel YAML + character registry YAML.
- `prompt_hash` — SHA-256 of `prompt_version || canonical_prompt || sorted(negative_constraints) || sorted(reference_paths)`.

An asset is regenerated only when: no asset exists for the current `prompt_hash`; **or** the
existing asset is `REJECTED`/`REGENERATE`; **or** `--force` was passed. `--force` allocates the
next version number and never touches an `APPROVED` asset — approval is checked before any write.

Writes are atomic: content is written to `<name>.tmp-<uuid>` in the destination directory, then
`os.replace`d. An interrupted run therefore leaves no half-written artifact and no `READY` asset
row, because the DB row is flipped to `READY` only after the replace succeeds and the file is
re-opened for verification.

## 5. Timing model

Timing is estimated, never measured:

```
duration_ms(segment) = words / wpm * 60_000
                     + sentence_pauses * 350 ms   (. ! ? …)
                     + clause_pauses  * 150 ms    (, ; :)
                     + paragraph_boundary * 500 ms
                     + explicit [[pause:N]] markers
```

A shot's duration is the exact sum of the durations of the sentences assigned to it — never
clamped and never re-normalised, so the manifest total always equals the script total. The
`[min_shot_seconds, max_shot_seconds]` window is a *packing guide* used when deciding where to
break between shots, not a constraint applied afterwards; a single long sentence is therefore
allowed to exceed the window rather than have its timing falsified. Frame quantisation to
25 fps happens only at CSV/timecode rendering, so accumulated rounding never shifts the stored
millisecond values. Every surface labels these values *tahmini* (estimated).

## 6. Error handling

`exceptions.py` defines an explicit hierarchy rooted at `TarihVideoFactoryError`:
`ConfigurationError`, `ValidationError`, `ScriptIngestError`, `PlanningError`,
`PromptCompilationError`, `GenerationError`, `ProviderError`, `BudgetExceededError`,
`QAError`, `StateTransitionError`, `StorageError`, `ExportError`.

Provider failures are retried with `tenacity` (bounded attempts, exponential backoff, only on
transient error classes) and then re-raised as `ProviderError` with a sanitised message. Invalid
LLM output is retried at most `planner_max_attempts` times with a corrective instruction, then
fails hard — never silently repaired.

## 7. Observability

`structlog` with a JSON renderer writes to `projects/<slug>/logs/pipeline.jsonl` and a
human-readable console renderer to stderr. Every event carries `project_id`, `run_id`, `stage`
and, where relevant, `shot_id`, `provider`, `model`, `duration_ms`, `attempt`, `status`.
A redaction processor drops any key matching `*key*`, `*token*`, `*secret*`, `*password*`.

`UsageRecord` rows capture provider, model, operation, token/image counts and cost — with cost
`None` when it cannot be computed safely.

## 8. Extension points (deliberately not built yet)

- **Async job queue** — services are synchronous but stage-pure: each takes a project and
  returns a result object. Wrapping a stage in a task queue requires no domain change; the
  `GenerationJob` model already carries `status`, `attempt`, `started_at`, `completed_at`.
- **Durable workflow engine** — `PipelineRun` + per-stage `GenerationJob` rows are the state a
  durable engine would need; stage functions are idempotent by hash.
- **PostgreSQL** — swap the URL; repositories and types are already portable.
- **Premiere** — `TimelineEntry` is the intermediate representation. Phase 1 renders it as CSV
  and HTML; Phase 2 renders the same objects as OTIO/FCPXML; Phase 3 feeds a UXP panel.
