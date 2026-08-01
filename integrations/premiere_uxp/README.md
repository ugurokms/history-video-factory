# Adobe Premiere Pro integration — roadmap

**Nothing in this directory is implemented.** It records the intended design so that phase 1
does not paint phase 3 into a corner.

## Where the phases stand

| Phase | Deliverable | Status |
|-------|-------------|--------|
| 1 | `shot_list.csv` + `edit_plan.html` | **Implemented** |
| 2 | OpenTimelineIO and/or FCP XML | Scaffold: `TimelineExporter` port, no adapter |
| 3 | Premiere UXP panel | Not started — this document |

All three phases render the *same* `TimelineEntry` objects
([`domain/timeline.py`](../../src/tarih_video_factory/domain/timeline.py)). Phase 2 and 3 add
serialisers, not a new intermediate representation.

## Phase 1 — what an editor does today

1. Run the pipeline; open `projects/<slug>/review/edit_plan.html`.
2. Import `projects/<slug>/assets/delivery/` into Premiere.
3. Place each clip at the `start_timecode` from `exports/shot_list.csv`.
4. Apply the suggested `motion_strategy` and transitions by hand.

The timecodes are **estimated**. They are a starting layout, not a lock.

## Phase 2 — timeline interchange

Add `OtioTimelineExporter` / `FcpXmlTimelineExporter` implementing
[`ports/timeline_exporter.py`](../../src/tarih_video_factory/ports/timeline_exporter.py). The
port returns a string, which covers both formats. Open question for ADR-005: OTIO is cleaner to
generate but needs a Premiere-side importer; FCP XML imports natively but is more awkward to
write. Likely answer: emit both.

## Phase 3 — what a UXP panel would do

A [UXP](https://developer.adobe.com/premiere-pro/uxp/) panel running inside Premiere would:

1. **Select a manifest.** File picker over `projects/*/exports/shot_manifest.json`. The panel
   reads the manifest and nothing else — it never re-runs planning or generation, so it cannot
   spend money.
2. **Validate before touching the project.** Check that `script_hash`, `channel_config_hash` and
   `character_registry_hash` are present, that every `asset_path` resolves on disk, and that the
   sequence frame rate matches `fps`. Report mismatches and stop; never half-import.
3. **Import assets.** Add `assets/delivery/*.png` to a bin named after the project slug,
   skipping files already imported (match on the asset checksum recorded in the manifest).
4. **Create or populate a sequence.** Create `<slug>_v<manifest_version>` at the manifest's
   `fps` and `delivery_width x delivery_height`, or offer to populate the active sequence.
5. **Place clips by timecode.** One clip per `TimelineEntry`, at `start_timecode`, trimmed to
   `duration_seconds`. Shots with no `asset_path` (archival, map, manual) become **gaps with a
   coloured marker**, so the missing work is visible on the timeline rather than silently absent.
6. **Add markers.** A comment marker per shot carrying `shot_id`, `visual_purpose`,
   `source_strategy`, the narration text and the QA/approval status.
7. **Attach metadata.** Write `shot_id`, `prompt_hash`, `script_segment_ids` and the source
   hashes into clip metadata, so a finished cut can be traced back to the script sentence and
   the exact prompt that produced each frame.
8. **Later: motion presets.** Map `motion_strategy` to standard presets — `KEN_BURNS_IN` to a
   scale ramp, `PAN_RIGHT` to a position ramp, and so on. Applied only on explicit request,
   because an editor's hand-tuned move must never be overwritten.

### Constraints the panel must respect

- **Read-only with respect to the pipeline.** The panel imports; it never plans, generates,
  approves or writes back into `projects/<slug>/`.
- **Idempotent.** Running it twice must not duplicate clips or markers.
- **Non-destructive.** It adds a new sequence by default and never edits an existing one without
  explicit confirmation.
- **Honest about timing.** The panel must label the sequence as built from *estimated* timings
  until voiceover alignment exists.

### Expected structure when built

```
integrations/premiere_uxp/
├── manifest.json          # UXP plugin manifest
├── index.html             # panel shell
├── src/
│   ├── main.js            # entry point, panel lifecycle
│   ├── manifest-reader.js # parse + validate shot_manifest.json
│   ├── importer.js        # bins and asset import
│   ├── sequence.js        # sequence creation and clip placement
│   └── markers.js         # markers and clip metadata
└── README.md
```
