# Implementation Plan — Vertical Slice v0.1

## Sequencing

| Step | Deliverable | Depends on |
|------|-------------|------------|
| 1 | Repo scaffold, `pyproject.toml`, uv env, ruff/mypy/pytest config, Makefile, `.env.example` | — |
| 2 | `domain/enums.py`, domain models, `exceptions.py` | 1 |
| 3 | `config.py` (pydantic-settings + YAML channel/character loaders), `logging.py` | 2 |
| 4 | `ports/*` Protocols (implemented + scaffold) | 2 |
| 5 | `db/` models, session, repositories; Alembic baseline migration | 2, 3 |
| 6 | `adapters/local_storage.py` (atomic writes, versioned paths) | 4 |
| 7 | `application/services/project_service.py`, `script_ingest_service.py` | 5, 6 |
| 8 | `adapters/mock/text_planner.py`, timing estimator, `shot_planning_service.py` | 7 |
| 9 | `prompt_compilation_service.py` + prompt templates | 8 |
| 10 | `adapters/mock/image_provider.py`, `generation_service.py` | 9 |
| 11 | `adapters/pillow_qa.py`, `qa_service.py` | 10 |
| 12 | `exporters/*`, `review_service.py`, `export_service.py`, Jinja templates | 11 |
| 13 | `application/pipeline.py`, `cli.py` | 12 |
| 14 | `adapters/openai/*` (opt-in, never called in tests) | 13 |
| 15 | `examples/reform/*` fixture | 8 |
| 16 | Tests: unit → contract → integration | all |
| 17 | CI workflow, README, AGENTS.md, `integrations/premiere_uxp/README.md` | 16 |

## Checklist

### Scaffold
- [x] `pyproject.toml` with src-layout, console script `tarih-video-factory`
- [x] Pinned dependency set; `uv.lock` generated
- [x] `ruff` (lint + format), `mypy --strict`-equivalent settings, `pytest` markers
- [x] `.env.example`, `.gitignore`, `Makefile`, `.pre-commit-config.yaml`
- [x] `AGENTS.md` contributor/agent rules

### Domain
- [x] Enums: `AssetType`, `SourceStrategy`, `WorkflowStatus`, `ApprovalStatus`, `LicenseStatus`,
      `QAStatus`, `AssetStatus`, `JobStatus`, `MotionStrategy`, `TransitionType`, `VisualPurpose`
- [x] `Project`, `ScriptDocument`, `ScriptSection`, `ScriptSegment`
- [x] `CharacterReference`, `CharacterPeriodVariant`
- [x] `Shot` (all required fields), `ShotManifest`
- [x] `Asset`, `AssetSource`, `GenerationJob`, `QAResult`, `ReviewDecision`, `TimelineEntry`,
      `UsageRecord`, `CompiledPrompt`, `PipelineRun`
- [x] State machine table + `validate_transition`

### Infrastructure
- [x] `Settings` via pydantic-settings (`TVF_` prefix + `OPENAI_*`)
- [x] Channel YAML model + character registry YAML model with validation
- [x] structlog JSON logging + secret redaction processor
- [x] SQLAlchemy 2 models, `Session` factory, repositories
- [x] Alembic env + baseline migration
- [x] `LocalStorage`: project tree, atomic write, versioned asset naming

### Pipeline stages
- [x] Ingest: normalise, hash, sections, segments with offsets, reject empty
- [x] Plan: mock planner (8–10 shots for the fixture), validation against script, timing
- [x] Compile prompts: canonical + provider + negatives + refs + hash
- [x] Generate: strategy routing, budget guard, idempotency, versioning, delivery derivative
- [x] QA: 10 technical checks, duplicate detection, roll-up
- [x] Review: Turkish HTML + decisions template + import/validate
- [x] Export: manifest JSON, CSV (UTF-8 BOM), edit plan HTML

### CLI
- [x] `init ingest plan compile-prompts generate qa review import-decisions export build status`
- [x] Mock defaults; `--force`, `--dry-run`, `--provider` flags
- [x] Turkish/bilingual output; non-zero exit on failure

### Tests
- [x] Unit: hashing, segmentation, timecode, state transitions, prompt hash determinism,
      asset versioning, YAML validation, character period validation, image QA, duplicates
- [x] Contract: `TextPlanner`, `ImageProvider`, `Storage`
- [x] Integration: full mock build, idempotent rerun, forced regeneration, failed generation,
      decision import, CSV export, HTML generation
- [x] OpenAI tests marked `openai` and deselected by default

### Deferred (ports + docs only)
- [x] `ArchiveProvider`, `VideoProvider`, `MapRenderer`, `AudioAlignmentProvider`,
      `TimelineExporter`, `VisualQA`
- [x] `integrations/premiere_uxp/README.md`

## Definition of done

`uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src` all
pass, and `uv run tarih-video-factory build reform --text-provider mock --image-provider mock`
produces a reviewable `projects/reform/review/edit_plan.html`.
