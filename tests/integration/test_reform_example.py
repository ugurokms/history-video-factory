"""The bundled Reform example must keep demonstrating what the documentation claims."""

from __future__ import annotations

import orjson
import pytest

from tarih_video_factory.application.container import ProviderChoice
from tarih_video_factory.domain.enums import AssetType, MotionStrategy, SourceStrategy
from tarih_video_factory.domain.timing import word_count
from tests.conftest import EXAMPLES_ROOT, REFORM_SCRIPT
from tests.tools.regenerate_reform_expectation import EXPECTATION, summarise

pytestmark = pytest.mark.integration


@pytest.fixture
def manifest(pipeline, reform_script):
    context = pipeline.init_project("reform")
    pipeline.ingest(context, reform_script)
    context = pipeline.projects.open("reform")
    _, plan = pipeline.plan(context, text_provider=ProviderChoice.MOCK)
    return plan


# -- the fixture script itself -----------------------------------------------------------------


def test_script_is_the_documented_length():
    text = REFORM_SCRIPT.read_text(encoding="utf-8")
    narration = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    assert 130 <= word_count(narration) <= 180


def test_script_covers_the_required_subject_matter():
    text = REFORM_SCRIPT.read_text(encoding="utf-8")
    for cue in ("1517", "endüljans", "Martin Luther", "matbaa", "Reform"):
        assert cue in text, cue


def test_script_is_utf8_with_turkish_characters():
    text = REFORM_SCRIPT.read_text(encoding="utf-8")
    assert any(character in text for character in "çğıİöşü")


def test_example_ships_both_configuration_files():
    assert (EXAMPLES_ROOT / "reform" / "config" / "channel.yaml").is_file()
    assert (EXAMPLES_ROOT / "reform" / "config" / "characters.yaml").is_file()


# -- what the plan must demonstrate ----------------------------------------------------------------


def test_plan_has_between_eight_and_ten_shots(manifest):
    assert 8 <= len(manifest.shots) <= 10


def test_plan_runs_for_a_sixty_to_ninety_second_video(manifest):
    seconds = manifest.total_estimated_duration_ms / 1000
    assert 60 <= seconds <= 90


def test_plan_recommends_one_archival_document(manifest):
    documents = [
        s
        for s in manifest.ordered_shots
        if s.asset_type is AssetType.ARCHIVAL_DOCUMENT
        and s.source_strategy is SourceStrategy.ARCHIVE_SEARCH
    ]
    assert len(documents) == 1
    assert documents[0].requires_human_approval is True


def test_plan_has_a_martin_luther_character_shot(manifest):
    luther = [s for s in manifest.ordered_shots if "martin_luther" in s.characters]
    assert luther
    assert any(s.asset_type is AssetType.PORTRAIT for s in luther)
    assert all(s.historical_period.year_start == 1517 for s in luther)


def test_plan_has_a_crowd_scene(manifest):
    assert any("crowded town square" in s.setting for s in manifest.ordered_shots)


def test_plan_has_a_printing_press_scene(manifest):
    presses = [s for s in manifest.ordered_shots if "printing workshop" in s.setting]
    assert presses
    assert presses[0].source_strategy is SourceStrategy.GENERATE


def test_plan_recommends_one_map(manifest):
    maps = [s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.MAP_RENDER]
    assert len(maps) == 1
    assert maps[0].asset_type is AssetType.HISTORICAL_MAP
    assert maps[0].requires_human_approval is True


def test_plan_recommends_one_reuse_with_crop(manifest):
    reuses = [s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.REUSE]
    assert len(reuses) == 1
    reuse = reuses[0]
    assert reuse.asset_type is AssetType.REUSE_WITH_CROP
    assert reuse.reuse_crop is not None
    source = manifest.shot_by_id(reuse.reuse_of_shot_id)
    assert source is not None
    assert source.sequence_number < reuse.sequence_number


def test_ai_video_is_recommended_sparingly_and_justified(manifest):
    videos = [s for s in manifest.ordered_shots if s.motion_strategy is MotionStrategy.AI_VIDEO]
    assert len(videos) <= 1
    for shot in videos:
        assert shot.video_generation is not None
        assert shot.video_generation.justification


def test_archive_and_map_shots_are_never_generated(manifest):
    for shot in manifest.ordered_shots:
        if shot.source_strategy in {SourceStrategy.ARCHIVE_SEARCH, SourceStrategy.MAP_RENDER}:
            assert not shot.is_generatable


def test_settings_do_not_leak_markdown_headings(manifest):
    """A heading is document structure, not a place name."""
    for shot in manifest.ordered_shots:
        assert "Başlangıcı" not in shot.setting


def test_visual_direction_is_labelled_as_interpretation(manifest):
    for shot in manifest.ordered_shots:
        assert any("Visual direction" in note for note in shot.visual_direction_notes)


def test_rationale_is_short_and_user_facing(manifest):
    rationale = manifest.editorial_rationale
    assert rationale
    assert len(rationale) < 400
    assert "tahmini" in rationale.lower()


# -- golden file ----------------------------------------------------------------------------------


def test_plan_matches_the_checked_in_expectation(manifest):
    """Guards the mock planner against accidental behavioural drift.

    Regenerate deliberately with:
        uv run python -m tests.tools.regenerate_reform_expectation
    """
    if not EXPECTATION.is_file():
        pytest.fail(
            f"missing golden file {EXPECTATION}. Generate it with "
            "`uv run python -m tests.tools.regenerate_reform_expectation`."
        )
    expected = orjson.loads(EXPECTATION.read_bytes())
    assert summarise(manifest) == expected
