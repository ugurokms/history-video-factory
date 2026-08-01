# ADR-001 — Core architecture: deterministic pipeline with bounded AI decision points

- **Status:** Accepted
- **Date:** 2026-08-01
- **Deciders:** Principal architect (initial implementation)

## Context

The product turns a Turkish documentary script into a shot-by-shot visual production plan and a
set of generated assets. The user's current workflow is a chain of chat prompts, which is
unreproducible, untraceable and expensive to re-run. The long-term system adds archival
research, deterministic maps, image-to-video, multimodal QA, voiceover alignment and a Premiere
integration.

The central architectural question: how much of the workflow should an LLM control?

## Decision

**1. Deterministic orchestration, bounded AI decision points.**
Python owns workflow ordering, file naming, state transitions, retries, caching, persistence,
validation, cost limits, licensing status, timeline maths, storage and error handling. LLMs are
called only for semantic judgement: shot planning now; visual QA and archival research later.
No autonomous agent controls the workflow.

**2. The central artifact is a typed `ShotManifest`, not a list of prompts.**
Prompts, images, videos, archival sources, QA results, review decisions and timeline entries are
all derived from or linked to `Shot` objects. A prompt is a *projection* of a shot, not the unit
of work.

**3. Hexagonal layering with a strict dependency rule.**
`domain` (pure Pydantic) ← `application` (services, orchestration) → `ports` (Protocols) ←
`adapters` (vendor SDKs, filesystem, rendering). Domain code may not import adapters. Future
providers (xAI video, Wikimedia archive, map renderer) enter as adapters behind existing ports
with no change to services.

**4. Two-step prompt production.**
The planner produces *structured visual intent* (purpose, characters, setting, composition,
camera, lighting, constraints). A separate deterministic `PromptCompilationService` renders that
intent into a canonical provider-neutral prompt plus a provider-specific prompt. The LLM never
emits the final vendor prompt as its only output.

**5. Strict structured outputs, bounded retries, hard failure.**
LLM responses are parsed into Pydantic models via the OpenAI Responses API's strict structured
output. Invalid output is retried a bounded number of times with a corrective instruction and
then raises `PlanningError`. No free-form Markdown/JSON parsing, no silent repair.

**6. Mock-first providers.**
`MockTextPlanner` and `MockImageProvider` are the defaults everywhere, including `build`. Real
providers require an explicit flag plus configuration plus (for images) an explicit
`OPENAI_ENABLE_IMAGE_GENERATION=true`. Tests never make paid calls.

**7. Content-hash idempotency with versioned, never-overwritten assets.**
`script_hash`, `config_hash` and `prompt_hash` decide whether work is needed. `--force` allocates
a new version; approved assets are immutable.

**8. Dual persistence: SQLite database plus portable JSON artifacts.**
The database is the state of record (queryable, transactional, migratable to PostgreSQL);
`shot_manifest.json` is a portable, diffable, hand-inspectable export. The JSON is not the only
persistence layer.

**9. Estimated timing now, forced alignment later.**
Timing is computed from words-per-minute plus punctuation and paragraph pauses and is labelled
*tahmini* everywhere. An `AudioAlignmentProvider` port is reserved.

**10. Generative models are never authoritative for geography or document text.**
`MAP_RENDER` and `ARCHIVE_SEARCH` strategies never route to an image model. Archival material
with `LicenseStatus.UNKNOWN` can never be auto-approved.

## Alternatives considered

| Alternative | Why rejected |
|-------------|--------------|
| Single autonomous agent with tools | Non-reproducible, unbounded cost, no resumability, no auditable link from image to sentence. The user's current pain *is* this pattern. |
| Prompt list as the central artifact | Cannot attach QA, licensing, timing, approval or provenance; cannot support reuse-with-crop, maps or archival material. |
| LLM emits final vendor prompts directly | Channel style rules become unenforceable and untestable; prompt hashes become unstable; switching image providers requires re-running the LLM. |
| Celery/Redis/Temporal from day one | Vertical slice runs in seconds on one machine; the infrastructure would exceed the product. Ports and `GenerationJob` rows keep the door open. |
| JSON files as the only persistence | No transactions, no queries across projects, no safe concurrent state, painful migration to a server deployment. |
| Free-form JSON parsing from the model | Silent corruption of the artifact everything else derives from. |
| Generating maps with an image model | Produces plausible but false borders, routes and labels — unacceptable for a history channel. |

## Consequences

**Positive**
- Reproducible: same inputs ⇒ same plan and prompt hashes.
- Cheap to iterate: the whole pipeline runs offline at zero cost in mock mode.
- Auditable: every asset traces to a script hash, config hash, prompt version, provider and model.
- Extensible: new providers are new adapters; new stages are new services.
- Testable: contract tests run against Protocols, integration tests against mocks.

**Negative / accepted costs**
- More code than a prompt-chaining script: ~10 modules of layering before the first image.
- The prompt compiler must be maintained as image models evolve.
- The mock planner's deterministic heuristics are not a substitute for evaluating the real
  planner; a plan that passes validation may still be editorially weak.
- Two persistence surfaces (DB + JSON) must be kept consistent; the DB is authoritative and JSON
  is regenerated from it on every export.

## Follow-ups

- ADR-002: archival provider licensing model and evidence storage.
- ADR-003: deterministic map rendering pipeline (GeoJSON → SVG → raster).
- ADR-004: image-to-video provider abstraction and async job polling.
- ADR-005: timeline interchange format selection (OTIO vs FCPXML) for Premiere phase 2.
