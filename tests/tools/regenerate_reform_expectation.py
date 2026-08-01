"""Regenerate ``examples/reform/expected/shot_summary.json``.

Run after an intentional change to the mock planner:

    uv run python -m tests.tools.regenerate_reform_expectation

The golden file records planning *structure* only — never prompt text or timings — so that
prompt wording can be improved without churning the fixture, while a change in planning
behaviour still fails the test loudly.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import orjson

from tarih_video_factory.application.container import Container, ProviderChoice
from tarih_video_factory.application.pipeline import Pipeline
from tarih_video_factory.config import Settings
from tarih_video_factory.domain.shot import ShotManifest

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_ROOT = REPO_ROOT / "examples"
EXPECTATION = EXAMPLES_ROOT / "reform" / "expected" / "shot_summary.json"


def build_summary() -> dict[str, object]:
    """Plan the Reform example in a throwaway workspace and summarise the result."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        settings = Settings(
            _env_file=None,  # type: ignore[call-arg]  # pydantic-settings runtime option
            projects_root=Path(temporary) / "projects",
            examples_root=EXAMPLES_ROOT,
            log_level="ERROR",
        )
        pipeline = Pipeline(Container(settings))
        try:
            context = pipeline.init_project("reform")
            pipeline.ingest(context, EXAMPLES_ROOT / "reform" / "input" / "script.md")
            context = pipeline.projects.open("reform")
            _, manifest = pipeline.plan(context, text_provider=ProviderChoice.MOCK)
            return summarise(manifest)
        finally:
            # Windows will not delete a SQLite file that still has an open connection.
            pipeline.projects.dispose()


def summarise(manifest: ShotManifest) -> dict[str, object]:
    """Return the structural summary that the golden file stores."""
    return {
        "shot_count": len(manifest.shots),
        "planner_provider": manifest.planner_provider,
        "shots": [
            {
                "id": shot.id,
                "sequence_number": shot.sequence_number,
                "script_segment_ids": shot.script_segment_ids,
                "asset_type": shot.asset_type.value,
                "source_strategy": shot.source_strategy.value,
                "visual_purpose": shot.visual_purpose.value,
                "motion_strategy": shot.motion_strategy.value,
                "characters": shot.characters,
                "setting": shot.setting,
                "requires_human_approval": shot.requires_human_approval,
                "reuse_of_shot_id": shot.reuse_of_shot_id,
                "year_start": shot.historical_period.year_start,
            }
            for shot in manifest.ordered_shots
        ],
    }


def main() -> None:
    """Write the golden file."""
    payload = orjson.dumps(build_summary(), option=orjson.OPT_INDENT_2 | orjson.OPT_SORT_KEYS)
    EXPECTATION.parent.mkdir(parents=True, exist_ok=True)
    EXPECTATION.write_bytes(payload + b"\n")
    print(f"wrote {EXPECTATION}")  # this is a developer tool


if __name__ == "__main__":
    main()
