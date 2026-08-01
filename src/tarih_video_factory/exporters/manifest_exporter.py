"""JSON artifact rendering.

These files are *exports*, not the state of record: they are regenerated from the database on
every export so that they can never drift. They exist so that a manifest is portable, diffable
and readable without the tool.
"""

from __future__ import annotations

from typing import Any

import orjson

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.qa import QAReport
from tarih_video_factory.domain.script import ScriptDocument
from tarih_video_factory.domain.shot import Shot, ShotManifest

__all__ = [
    "render_compiled_prompts",
    "render_json",
    "render_manifest",
    "render_manifest_schema",
    "render_qa_report",
    "render_script_document",
]

_JSON_OPTIONS = orjson.OPT_INDENT_2 | orjson.OPT_SORT_KEYS


def render_json(payload: Any) -> str:
    """Serialise a JSON-safe payload with stable key ordering and a trailing newline."""
    return orjson.dumps(payload, option=_JSON_OPTIONS).decode("utf-8") + "\n"


def _dump(model: DomainModel) -> dict[str, Any]:
    payload: dict[str, Any] = model.model_dump(mode="json")
    return payload


def render_manifest(manifest: ShotManifest) -> str:
    """Return the portable ``shot_manifest.json``."""
    payload = _dump(manifest.revalidate())
    # Derived values are included so the file is useful without re-deriving them.
    payload["total_estimated_duration_ms"] = manifest.total_estimated_duration_ms
    payload["shot_count"] = len(manifest.shots)
    payload["timing_is_estimated"] = True
    return render_json(payload)


def render_manifest_schema() -> str:
    """Return the JSON Schema of the manifest, for downstream consumers."""
    return render_json(ShotManifest.model_json_schema())


def render_script_document(document: ScriptDocument) -> str:
    """Return the ingested script document as JSON."""
    return render_json(_dump(document))


def render_qa_report(report: QAReport) -> str:
    """Return the QA report as JSON, with the roll-up status included."""
    payload = _dump(report)
    payload["status"] = report.status.value
    payload["failure_count"] = report.failure_count
    return render_json(payload)


def render_compiled_prompts(shots: list[Shot]) -> str:
    """Return every compiled prompt, keyed by shot id.

    Shots without a compiled prompt (archival, map, reuse and manual strategies) are listed with
    the reason, so the file is a complete picture rather than a silent subset.
    """
    entries: list[dict[str, Any]] = []
    for shot in sorted(shots, key=lambda item: item.sequence_number):
        if shot.prompt is None:
            entries.append(
                {
                    "shot_id": shot.id,
                    "sequence_number": shot.sequence_number,
                    "compiled": False,
                    "reason": (
                        f"source_strategy={shot.source_strategy.value} is not routed to an "
                        "image provider in this release"
                    ),
                }
            )
            continue
        entries.append(
            {
                "shot_id": shot.id,
                "sequence_number": shot.sequence_number,
                "compiled": True,
                **_dump(shot.prompt),
            }
        )
    return render_json({"prompts": entries, "count": len(entries)})
