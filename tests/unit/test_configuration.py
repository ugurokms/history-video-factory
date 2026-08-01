"""Channel YAML and character registry validation, plus configuration hashing."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from tarih_video_factory.config import canonical_hash, load_channel_config, load_character_registry
from tarih_video_factory.domain.character import CharacterReference
from tarih_video_factory.domain.enums import ApprovalStatus
from tarih_video_factory.exceptions import ConfigurationError
from tests.conftest import REFORM_CHANNEL, REFORM_CHARACTERS

# -- channel configuration -----------------------------------------------------------------------


def test_reform_channel_config_loads():
    channel = load_channel_config(REFORM_CHANNEL)
    assert channel.channel.name == "Tarih Ne Der"
    assert channel.channel.language == "tr"
    assert channel.video.delivery_width == 1920
    assert channel.video.default_fps == 25
    assert channel.video.estimated_words_per_minute == 135
    assert channel.visual_style.accidental_text_allowed is False
    assert channel.historical_rules.maps_require_deterministic_rendering is True


def test_missing_channel_file_is_a_configuration_error(tmp_path: Path):
    with pytest.raises(ConfigurationError, match="not found"):
        load_channel_config(tmp_path / "nope.yaml")


def test_invalid_yaml_is_a_configuration_error(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("channel: [unclosed\n", encoding="utf-8")
    with pytest.raises(ConfigurationError, match="not valid YAML"):
        load_channel_config(path)


def test_unknown_key_is_rejected(tmp_path: Path):
    path = tmp_path / "extra.yaml"
    path.write_text(yaml.safe_dump({"channel": {"name": "X"}, "surprise": True}), encoding="utf-8")
    with pytest.raises(ConfigurationError, match="invalid channel configuration"):
        load_channel_config(path)


def test_aspect_ratio_must_agree_with_the_resolution(tmp_path: Path):
    path = tmp_path / "ratio.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "channel": {"name": "X"},
                "video": {
                    "aspect_ratio": "16:9",
                    "delivery_width": 1000,
                    "delivery_height": 1000,
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="disagrees"):
        load_channel_config(path)


def test_planning_window_must_be_ordered(tmp_path: Path):
    path = tmp_path / "planning.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "channel": {"name": "X"},
                "planning": {
                    "min_shot_seconds": 9.0,
                    "target_shot_seconds": 5.0,
                    "max_shot_seconds": 6.0,
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="min <= target <= max"):
        load_channel_config(path)


# -- character registry ----------------------------------------------------------------------------


def test_reform_registry_loads_every_placeholder_character():
    registry = load_character_registry(REFORM_CHARACTERS)
    assert set(registry.ids) == {
        "martin_luther",
        "johann_tetzel",
        "albrecht_brandenburg",
        "pope_leo_x",
        "charles_v",
        "frederick_the_wise",
        "jakob_fugger",
        "suleiman_the_magnificent",
    }


def test_registry_accepts_a_bare_list(tmp_path: Path):
    path = tmp_path / "list.yaml"
    path.write_text(
        yaml.safe_dump([{"id": "a_person", "display_name": "A Person"}]), encoding="utf-8"
    )
    assert load_character_registry(path).ids == ["a_person"]


def test_empty_registry_is_valid(tmp_path: Path):
    path = tmp_path / "empty.yaml"
    path.write_text("characters: []\n", encoding="utf-8")
    assert load_character_registry(path).characters == []


def test_reference_image_files_are_not_required_to_exist():
    registry = load_character_registry(REFORM_CHARACTERS)
    luther = registry.get("martin_luther")
    assert luther is not None
    assert luther.primary_reference_path
    assert not Path(luther.primary_reference_path).exists()


# -- character period rules ------------------------------------------------------------------------


def test_variant_selection_follows_the_scene_year():
    registry = load_character_registry(REFORM_CHARACTERS)
    luther = registry.get("martin_luther")
    assert luther is not None
    assert luther.variant_for_year(1517).id == "augustinian_friar"
    assert luther.variant_for_year(1530).id == "reformer"
    assert luther.variant_for_year(1490) is None


def test_age_is_derived_from_the_scene_year():
    registry = load_character_registry(REFORM_CHARACTERS)
    luther = registry.get("martin_luther")
    assert luther is not None
    assert luther.age_in_year(1517) == 34


def test_charles_v_has_an_age_appropriate_early_variant():
    registry = load_character_registry(REFORM_CHARACTERS)
    charles = registry.get("charles_v")
    assert charles is not None
    assert charles.age_in_year(1517) == 17
    assert charles.variant_for_year(1517).id == "young_king"
    assert charles.variant_for_year(1540).id == "emperor"


def test_suleiman_is_not_elderly_in_the_early_1520s():
    registry = load_character_registry(REFORM_CHARACTERS)
    suleiman = registry.get("suleiman_the_magnificent")
    assert suleiman is not None
    variant = suleiman.variant_for_year(1522)
    assert variant is not None
    assert variant.id == "young_sultan"
    assert "never white-bearded" in (variant.age_guidance or "")
    assert suleiman.age_in_year(1522) == 28


def test_liveness_check_bounds_a_character_to_their_lifetime():
    registry = load_character_registry(REFORM_CHARACTERS)
    leo = registry.get("pope_leo_x")
    assert leo is not None
    assert leo.is_alive_in_year(1517)
    assert not leo.is_alive_in_year(1600)
    assert not leo.is_alive_in_year(1400)


def test_overlapping_variants_are_rejected():
    with pytest.raises(ValueError, match="overlap"):
        CharacterReference(
            id="x_person",
            display_name="X",
            birth_year=1400,
            death_year=1500,
            variants=[
                {
                    "id": "variant_a",
                    "label": "A",
                    "valid_from_year": 1420,
                    "valid_to_year": 1450,
                    "clothing": "robe",
                },
                {
                    "id": "variant_b",
                    "label": "B",
                    "valid_from_year": 1445,
                    "valid_to_year": 1470,
                    "clothing": "cloak",
                },
            ],
        )


def test_variant_outside_the_lifetime_is_rejected():
    with pytest.raises(ValueError, match="beyond the lifetime"):
        CharacterReference(
            id="x_person",
            display_name="X",
            birth_year=1400,
            death_year=1450,
            variants=[
                {
                    "id": "variant_a",
                    "label": "A",
                    "valid_from_year": 1440,
                    "valid_to_year": 1480,
                    "clothing": "robe",
                }
            ],
        )


def test_duplicate_character_ids_are_rejected(tmp_path: Path):
    path = tmp_path / "dupes.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "characters": [
                    {"id": "same_one", "display_name": "A"},
                    {"id": "same_one", "display_name": "B"},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigurationError, match="duplicate character id"):
        load_character_registry(path)


def test_placeholder_characters_are_not_pre_approved():
    registry = load_character_registry(REFORM_CHARACTERS)
    assert all(c.approval_status is ApprovalStatus.PENDING for c in registry.characters)


# -- hashing ---------------------------------------------------------------------------------------


def test_config_hash_is_stable_across_loads():
    assert canonical_hash(load_channel_config(REFORM_CHANNEL)) == canonical_hash(
        load_channel_config(REFORM_CHANNEL)
    )


def test_config_hash_ignores_comments_and_key_order(tmp_path: Path):
    original = yaml.safe_load(REFORM_CHANNEL.read_text(encoding="utf-8"))
    shuffled = tmp_path / "shuffled.yaml"
    shuffled.write_text(
        "# a comment that must not matter\n" + yaml.safe_dump(original, sort_keys=True),
        encoding="utf-8",
    )
    assert canonical_hash(load_channel_config(shuffled)) == canonical_hash(
        load_channel_config(REFORM_CHANNEL)
    )


def test_config_hash_changes_when_a_rule_changes(tmp_path: Path):
    data = yaml.safe_load(REFORM_CHANNEL.read_text(encoding="utf-8"))
    data["visual_style"]["contrast"] = "low"
    changed = tmp_path / "changed.yaml"
    changed.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert canonical_hash(load_channel_config(changed)) != canonical_hash(
        load_channel_config(REFORM_CHANNEL)
    )
