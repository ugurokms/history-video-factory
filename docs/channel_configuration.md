# Channel Configuration

Channel rules are data, not code. They live in `projects/<slug>/config/channel.yaml` (seeded
from `examples/reform/config/channel.yaml`) and are loaded into the `ChannelConfig` Pydantic
model. Application services never hardcode style rules; the prompt compiler and the planner read
them from this model.

## Loading order

1. `projects/<slug>/config/channel.yaml` — project override (authoritative).
2. `TVF_CHANNEL_CONFIG_PATH` environment variable — explicit path.
3. Packaged default — `tarih_video_factory/resources/channel.default.yaml`.

The SHA-256 of the canonicalised YAML becomes `channel_config_hash`, recorded on every manifest
and asset for traceability.

## Sections

### `channel`
`name`, `language` (BCP-47, default `tr`), `content_type`, `target_platform`.

### `video`
`aspect_ratio` (`W:H`), `delivery_width`, `delivery_height`, `default_fps`,
`estimated_words_per_minute`. Aspect ratio must agree with width/height within tolerance.

### `visual_style`
Free-text `description` plus machine-readable rules. The boolean `*_allowed` flags are compiled
directly into negative constraints when `false`:

| Flag | Negative constraint added when `false` |
|------|----------------------------------------|
| `modern_objects_allowed` | `no modern objects`, `no anachronistic technology` |
| `modern_flags_allowed` | `no modern national flags` |
| `modern_borders_allowed` | `no modern political borders` |
| `watermark_allowed` | `no watermark`, `no logo`, `no signature` |
| `collage_allowed` | `no collage layout`, `no split screen` |
| `accidental_text_allowed` | `no text`, `no lettering`, `no captions`, `no garbled writing` |

`accidental_text_allowed=false` is **suppressed** for `TEXT_CARD` and
`ARCHIVAL_DOCUMENT`-styled shots, and when the shot explicitly requests on-screen Turkish text —
a negative constraint must never contradict the requested scene.

`palette.shadows` / `palette.highlights`, `contrast`, `texture`,
`max_primary_focal_elements`, `mobile_readability` shape the positive part of the prompt.

### `composition`
`edge_safe_margin_percent`, `face_readability_priority`, `clear_silhouettes`,
`avoid_crowded_compositions`.

### `historical_rules`
`use_period_appropriate_clothing`, `preserve_character_age_by_date`,
`preserve_character_identity`, `do_not_invent_document_text`,
`maps_require_deterministic_rendering`.

`maps_require_deterministic_rendering: true` makes the generation service refuse to route
`MAP_RENDER` shots to an image model — maps are deferred to the future `MapRenderer`.

`do_not_invent_document_text: true` adds `no invented document text` / `no fabricated
manuscript wording` to archival-document-styled shots.

### `generation`
`prompt_language` (`en` recommended for model quality), `preserve_turkish_proper_nouns`,
`ordinary_scene_images_contain_no_text`, `output_format`.

### `planning`
Planner tuning, all optional with defaults: `min_shot_seconds` (3.0), `target_shot_seconds`
(6.0), `max_shot_seconds` (9.0), `max_shots`, `allow_ai_video`, `allow_reuse_with_crop`,
`allow_archive_search`, `allow_map_render`.

### `budget`
`max_images_per_run`, `max_image_cost_usd`, `max_text_planning_cost_usd`, `max_retries`.
Ceilings are checked *before* a provider call. When a provider does not report cost reliably,
`UsageRecord.cost_usd` is `None` — the system records usage and marks cost unknown rather than
inventing a number.

## Default configuration

See [`examples/reform/config/channel.yaml`](../examples/reform/config/channel.yaml) — the
"Tarih Ne Der" Turkish historical documentary profile: 16:9 1920×1080 @ 25 fps, 135 wpm,
cinematic historical realism with restrained oil-painting influence, dark navy / blue-black /
deep brown shadows against warm gold and amber highlights, high contrast, subtle canvas texture,
at most three primary focal elements, mobile-readable, and no modern objects, flags, borders,
watermarks, collages or accidental text.

## Character registry

`projects/<slug>/config/characters.yaml` → `CharacterRegistry`. Each entry:

```yaml
- id: martin_luther
  display_name: "Martin Luther"
  primary_reference_path: "config/references/martin_luther/primary.png"
  birth_year: 1483
  death_year: 1546
  facial_traits: ["broad face", "strong jaw", "dark brown eyes"]
  prohibited_traits: ["modern eyeglasses", "clean-shaven modern haircut"]
  historical_notes: "Augustinian friar until 1524."
  source_attribution: "Portraits by Lucas Cranach the Elder (public domain)."
  approval_status: APPROVED
  variants:
    - id: augustinian_friar
      label: "Augustinian friar"
      valid_from_year: 1505
      valid_to_year: 1524
      clothing: "black Augustinian friar's habit with cowl, tonsured head"
      age_guidance: "lean, early thirties"
      reference_path: "config/references/martin_luther/1517_friar.png"
```

### Validation rules

- Variant date ranges must lie inside the character's lifetime and must not overlap.
- Selecting a variant for a shot uses the shot's `historical_period.year_start`; if no variant
  covers that year the compiler raises a `PromptCompilationError` listing the valid ranges.
- `preserve_character_age_by_date: true` injects an explicit age instruction derived from
  `scene_year - birth_year`.
- `prohibited_traits` are merged into the shot's negative constraints.
- Reference image files are **not** required to exist in mock mode; paths are recorded and only
  read by a real provider. A missing file at real-generation time is a `GenerationError`.
- A character whose `approval_status` is not `APPROVED` triggers
  `requires_human_approval=true` on any shot that uses it.

Worked constraints from the Reform example:

| Rule | Mechanism |
|------|-----------|
| Early Luther wears the Augustinian robe | `augustinian_friar` variant covers 1505–1524 |
| Later Luther wears black reformer clothing and cap | `reformer` variant covers 1525–1546 |
| Character age matches the scene date | age instruction from `scene_year - birth_year` |
| Charles V is age-appropriate | `young_king` 1516–1529 vs `emperor` 1530–1556 |
| Süleyman is not elderly in an early-1520s scene | `young_sultan` 1520–1535 variant + age instruction |

The SHA-256 of the canonicalised registry becomes `character_registry_hash`.
