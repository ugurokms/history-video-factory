# Shot Manifest Schema

The `ShotManifest` is the central artifact. Everything downstream — prompts, images, QA results,
review decisions, CSV rows, the future Premiere timeline — is derived from or linked to it.

Authoritative definition: [`src/tarih_video_factory/domain/shot.py`](../src/tarih_video_factory/domain/shot.py).
This document describes the contract; regenerate the JSON Schema with:

```
uv run tarih-video-factory export <slug>      # writes planning/shot_manifest.schema.json
```

## ShotManifest

| Field | Type | Notes |
|-------|------|-------|
| `id` | UUID | Stable manifest identity |
| `project_id` | UUID | Owning project |
| `version` | int ≥ 1 | Incremented on re-plan |
| `script_hash` | sha256 hex | Ties the manifest to exact script bytes |
| `channel_config_hash` | sha256 hex | Ties it to the channel rules used |
| `character_registry_hash` | sha256 hex | Ties it to the character registry used |
| `planner_provider` | str | `mock` \| `openai` |
| `planner_model` | str \| null | Model id when a real provider was used |
| `total_estimated_duration_ms` | int | Sum of shot durations |
| `editorial_rationale` | str | Concise, user-facing. **Never chain-of-thought.** |
| `shots` | list[Shot] | Ordered by `sequence_number`, contiguous from 1 |
| `created_at` / `updated_at` | datetime (UTC) | |

Validators: `sequence_number`s are `1..N` without gaps; shot IDs are unique and match `^S\d{3,}$`;
`estimated_start_ms` of shot *n+1* equals `estimated_end_ms` of shot *n*.

## Shot

| Field | Type | Notes |
|-------|------|-------|
| `id` | `S001` style | Human-readable, sequential, stable |
| `uid` | UUID | Internal identity |
| `sequence_number` | int ≥ 1 | 1-based position |
| `script_segment_ids` | list[str] ≥ 1 | Must exist in the ingested document |
| `narration_text` | str | Contiguous slice of the normalised script |
| `script_char_start` / `script_char_end` | int | Offsets into the normalised script |
| `estimated_start_ms` / `estimated_end_ms` / `estimated_duration_ms` | int | **Estimated** |
| `visual_purpose` | `VisualPurpose` | Why this shot exists editorially |
| `asset_type` | `AssetType` | What kind of visual it is |
| `source_strategy` | `SourceStrategy` | How it will be obtained |
| `characters` | list[str] | Character registry IDs |
| `setting` | str | Place/scene description (English visual direction) |
| `historical_period` | `HistoricalPeriod` | `label`, `year_start`, `year_end`, `region` |
| `historical_constraints` | list[str] | Positive period rules to honour |
| `composition` | `CompositionSpec` | framing, subject placement, depth, focal elements |
| `camera` | `CameraSpec` | shot size, angle, lens, distance |
| `lighting` | `LightingSpec` | key, mood, palette hints |
| `channel_style_tags` | list[str] | Applied channel style identifiers |
| `on_screen_text` | str \| null | Turkish text that must appear verbatim in frame; suppresses the "no text" negatives |
| `prompt` | `CompiledPrompt` \| null | Filled by the prompt compiler |
| `negative_constraints` | list[str] | Prohibitions compiled for this shot |
| `motion_strategy` | `MotionStrategy` | `STATIC`, `KEN_BURNS_IN`, …, `AI_VIDEO` |
| `video_generation` | `VideoGenerationSpec` \| null | Requested only when motion adds meaning |
| `transition_in` / `transition_out` | `TransitionType` | Editor guidance |
| `asset_ids` | list[UUID] | Assets produced for this shot |
| `qa_status` | `QAStatus` | `PENDING` \| `PASS` \| `WARN` \| `FAIL` \| `SKIPPED` |
| `approval_status` | `ApprovalStatus` | `PENDING` \| `APPROVED` \| `REJECTED` \| `REGENERATE` \| `MANUAL_REPLACEMENT_REQUIRED` |
| `requires_human_approval` | bool | Set for archival/map/sensitive shots |
| `reuse_of_shot_id` | str \| null | Set when `source_strategy=REUSE` |
| `reuse_crop` | `CropSpec` \| null | Normalised crop rectangle for reuse |
| `visual_direction_notes` | list[str] | Interpretation, explicitly *not* historical fact |
| `version` | int ≥ 1 | Shot revision |
| `created_at` / `updated_at` | datetime (UTC) | |

### Invariants

1. `estimated_end_ms > estimated_start_ms`, and `estimated_duration_ms == end - start`.
2. `script_char_end > script_char_start`; the slice equals `narration_text` after whitespace
   normalisation.
3. `source_strategy=REUSE` ⇒ `reuse_of_shot_id` refers to an earlier shot.
4. `source_strategy=MAP_RENDER` ⇒ `asset_type ∈ {HISTORICAL_MAP, GENERATED_MAP}` and the shot is
   never routed to an image model.
5. `source_strategy=ARCHIVE_SEARCH` ⇒ `requires_human_approval` is true.
6. `motion_strategy=AI_VIDEO` ⇒ `video_generation` is present.
7. `asset_type=TEXT_CARD` ⇒ "no text" negative constraints are suppressed.

## CompiledPrompt

| Field | Type | Notes |
|-------|------|-------|
| `canonical_prompt` | str | Provider-neutral English prompt |
| `provider_prompt` | str | Provider-specific rendering |
| `negative_constraints` | list[str] | Sorted, de-duplicated |
| `reference_image_paths` | list[str] | Project-relative POSIX paths |
| `prompt_version` | str | e.g. `p1` — bump invalidates caches |
| `prompt_hash` | sha256 hex | `sha256(version‖canonical‖sorted(neg)‖sorted(refs))` |
| `compiled_at` | datetime (UTC) | |
| `target_provider` | str | `mock` \| `openai` |

## Asset

`id`, `shot_id`, `version`, `asset_type`, `status` (`PENDING`/`GENERATING`/`READY`/`FAILED`/
`SUPERSEDED`), `original_path`, `delivery_path`, `width`, `height`, `checksum_sha256`,
`bytes`, `mime_type`, `provider`, `model`, `prompt_hash`, `transformation` (crop/letterbox
record), `source` (`AssetSource`: origin, url, institution, creator, date, license status,
license evidence), `created_at`.

`AssetSource.license_status = UNKNOWN` may never be treated as approved.

## TimelineEntry

`shot_id`, `sequence_number`, `start_ms`, `end_ms`, `start_timecode`, `end_timecode`,
`duration_seconds`, `fps`, `asset_path`, `narration_text`, `motion_strategy`,
`transition_in`, `transition_out`, `approval_status`, `qa_status`, `timing_is_estimated` (always
`true` in v0.1).
