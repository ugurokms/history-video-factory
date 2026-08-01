# Tarih Video Factory — Product Requirements (v0.1)

## 1. Product summary

Tarih Video Factory is a pipeline that turns a Turkish historical documentary script into a
production-ready visual plan: a typed shot manifest, compiled image prompts, generated (or
placeholder) images, technical QA results, a Turkish human-review page, and a timecoded edit
plan that an editor can follow inside Adobe Premiere Pro.

The product replaces a manual, chat-driven workflow (copy script into a chat assistant, ask for
scenes, ask for prompts, paste prompts into an image tool, download files, rename them by hand,
rebuild the ordering in Premiere) with a deterministic, resumable, auditable pipeline.

## 2. Target user

A single Turkish YouTube history documentary creator (channel: *Tarih Ne Der*), working alone
or with one editor. Comfortable with a terminal, not a software engineer. Produces
10–20 minute documentaries; each needs 100–200 visuals.

Current pain points:

- Scene splitting is redone from scratch for every video and is not reproducible.
- Prompts drift: the same character looks different in shot 4 and shot 40.
- No record of *which* sentence a given image belongs to.
- Manual file naming and manual Premiere placement consume hours.
- Archival material licensing is tracked in the creator's head, not in data.

## 3. Scope of the first release (vertical slice)

In scope, end to end, for a 60–90 second Turkish script:

| # | Capability | Notes |
|---|------------|-------|
| 1 | Project initialisation | Per-project directory + SQLite database |
| 2 | Turkish script ingestion | UTF-8, SHA-256 hashed, offset-preserving segmentation |
| 3 | Shot planning | `MockTextPlanner` (default) and `OpenAITextPlanner` (opt-in) |
| 4 | Prompt compilation | Deterministic, configuration-driven, provider-neutral + provider-specific |
| 5 | Image generation | `MockImageProvider` (default) and `OpenAIImageProvider` (opt-in) |
| 6 | Technical QA | Pillow-based file/format/dimension/luminance/duplicate checks |
| 7 | Human review | Self-contained Turkish static HTML + `review_decisions.json` round trip |
| 8 | Export | `shot_manifest.json`, `shot_list.csv`, `edit_plan.html` with estimated timecode |
| 9 | Idempotency | Content-hash driven; `--force` creates a new version, never overwrites |
| 10 | Observability | Structured JSON logs, run IDs, usage records, cost ceilings |

Explicitly **out of scope** for this release (ports and documentation only):

- Archival research against Wikimedia / Met / LoC / Europeana / Rijksmuseum.
- Map rendering (GeoJSON/SVG).
- Image-to-video generation (xAI/Grok or other).
- Multimodal "is this historically correct?" visual QA.
- Voiceover transcription and forced alignment.
- OpenTimelineIO / FCP XML / Premiere UXP panel.
- Any web UI, job queue, or multi-user support.

## 4. Functional requirements

### FR-1 Project lifecycle
- `init` creates a project slug, directory tree and database.
- Every project has exactly one `WorkflowStatus`, advanced only through validated transitions.
- `status` reports the current state, counts and last error.

### FR-2 Script ingestion
- Input: UTF-8 Markdown or plain text, Turkish.
- The original bytes are preserved; only line endings are normalised (`\r\n`/`\r` → `\n`).
- SHA-256 is computed over the normalised text and recorded as `script_hash`.
- Headings (`#`..`######`) create `ScriptSection`s; blank-line-separated paragraphs create
  `ScriptSegment`s with stable IDs (`SEG001`…) and exact `char_start`/`char_end` offsets into
  the normalised text.
- Empty or whitespace-only scripts are rejected with a clear validation error.
- The LLM is **never** invoked during ingestion.

### FR-3 Shot planning
- The planner receives script segments, channel configuration, character registry and planning
  constraints; it returns a `ShotManifest` validated against the Pydantic schema.
- Every shot references ≥1 existing segment ID and carries the union of those segments' offsets.
- Narration text per shot must be a contiguous slice of the source script — the planner may not
  invent narration.
- Each shot is classified with an `AssetType` and a `SourceStrategy`.
- Target visual cadence is ~4–8 s per shot (configurable); durations are not forced to be equal.
- Shots that need archival documents, maps, or human sign-off are flagged, not silently generated.
- The planner returns a short editorial rationale (user-facing), never chain-of-thought.

### FR-4 Prompt compilation
- Prompts are composed from channel style + period + setting + characters + composition +
  camera + lighting + historical constraints + negative constraints.
- Output: canonical (provider-neutral) prompt, provider prompt, negative constraint list,
  reference image paths, prompt version, and a deterministic SHA-256 `prompt_hash`.
- Prompt text is English; Turkish proper nouns, dates and requested on-screen Turkish text are
  preserved verbatim.
- Negative constraints that contradict the scene are removed (e.g. a `TEXT_CARD` shot does not
  get "no text").

### FR-5 Generation
- Default provider is `mock`; real providers require explicit `--provider openai` **and**
  `OPENAI_ENABLE_IMAGE_GENERATION=true` **and** an API key.
- Only shots with `source_strategy=GENERATE` are generated. `ARCHIVE_SEARCH`, `MAP_RENDER`,
  `REUSE` and `MANUAL` shots remain planned and are reported as deferred.
- Assets are versioned: `S001_v001_<provider>_original.png`, `S001_v001_delivery_1920x1080.png`.
- An approved asset is never overwritten; `--force` creates `v002`.
- A failed or interrupted generation never yields an asset in `READY` state.

### FR-6 Technical QA
- Per asset: existence, decodability, format, non-zero dimensions, aspect-ratio tolerance,
  delivery resolution, not-all-black, not-blank (low variance), checksum present, no duplicate
  checksum within the project.
- Each check produces a persisted `QAResult`. Any `FAIL` marks the shot `qa_status=FAIL`.

### FR-7 Human review
- A single self-contained `review.html` (Turkish UI) renders every shot with its narration,
  estimated time range, purpose, asset type, image (embedded as a data URI so the file works
  from `file://`), prompts, constraints, character references, QA status and approval status.
- `review_decisions.json` is emitted as a template and re-imported via `import-decisions`,
  which validates decisions against known shot IDs and the `ApprovalStatus` enum.

### FR-8 Export
- `shot_manifest.json` (portable, full fidelity), `shot_list.csv` (editor-facing, timecoded),
  `edit_plan.html` (human-readable summary).
- Timing is **estimated** from words-per-minute + punctuation pauses + paragraph boundaries and
  is labelled as such everywhere it appears.
- Default 25 fps; timecodes are `HH:MM:SS:FF`.

### FR-9 Cost and safety
- Configurable ceilings: max images per run, max image cost, max text planning cost, max retries.
- Exceeding a ceiling aborts the stage with a clear error before the call is made.
- When provider cost cannot be computed reliably, cost is recorded as unknown (`None`), never
  invented.
- API keys are never logged; environment dumps are never logged.

## 5. Non-functional requirements

- **Determinism** — same script + config + prompt version ⇒ same prompt hashes and same plan
  under the mock planner.
- **Idempotency** — re-running `build` performs no regeneration when nothing changed.
- **Traceability** — every artifact records script hash, channel config hash, character registry
  hash, prompt version, provider, model and UTC timestamp.
- **Portability** — SQLite for the MVP with a PostgreSQL-compatible schema; no SQLite-only types.
- **Turkish correctness** — `ç ğ ı İ ö ş ü` survive ingestion, segmentation, JSON, CSV
  (UTF-8 BOM for Excel) and HTML.
- **Offline capability** — the whole pipeline runs with no network access in mock mode.
- **Testability** — no test may make a paid API call.

## 6. Acceptance criteria

The release is accepted when all 17 criteria in the project brief hold; the demonstration
command is:

```
uv run tarih-video-factory build reform --text-provider mock --image-provider mock
```

followed by opening `projects/reform/review/edit_plan.html`.

## 7. Assumptions

1. One creator, one machine, local filesystem storage. No concurrent writers per project.
2. Scripts are authored elsewhere (Word/Notion) and exported as UTF-8 Markdown.
3. Turkish narration timing is adequately approximated by words-per-minute; the real voiceover
   will be aligned in a later release.
4. `gpt-image-2` is the intended image model, configured by environment variable. The code does
   not depend on any capability beyond "prompt (+ optional reference images) → PNG bytes".
5. Character reference images may be absent in mock mode; the registry validates paths lazily.
6. The creator will review every shot before generation spend; approval is a hard gate for
   archival/licensed material.

## 8. Open risks

| ID | Risk | Mitigation in this release |
|----|------|----------------------------|
| R-1 | LLM returns a plan that does not match the script | Strict structured output + post-validation that every shot's narration is a real slice of the script; bounded retry then hard fail |
| R-2 | Character appearance drifts between shots | Central character registry + period variants injected into every prompt; reference image paths carried through |
| R-3 | Estimated timing diverges from the recorded voiceover | All timings labelled *tahmini*; `AudioAlignment` port reserved |
| R-4 | Image model renders garbled text | Channel rule `accidental_text_allowed: false` compiled into negative constraints for every non-text-card shot |
| R-5 | Archival licensing mistakes | `LicenseStatus.UNKNOWN` can never be auto-approved; archival strategy is manual-only in the MVP |
| R-6 | Uncontrolled API spend | Mock default, explicit opt-in flag, per-run image and cost ceilings, dry-run mode |
| R-7 | Provider API drift (image/video SDK surface) | Vendor calls isolated in adapters; the OpenAI image call surface is intentionally minimal |
| R-8 | A generative model used as a source of historical geography | `MAP_RENDER` never routes to an image model; enforced by strategy routing in the generation service |
