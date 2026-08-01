"""Domain model invariants that protect the central artifact."""

from __future__ import annotations

import pytest

from tarih_video_factory.domain.enums import (
    AssetType,
    LicenseStatus,
    MotionStrategy,
    SourceStrategy,
    VisualPurpose,
    license_permits_auto_approval,
)
from tarih_video_factory.domain.shot import (
    CropSpec,
    HistoricalPeriod,
    Shot,
    ShotManifest,
    format_shot_id,
)
from tarih_video_factory.domain.source import AssetOrigin, AssetSource

PERIOD = HistoricalPeriod(label="1517", year_start=1517, year_end=1517)
HASH = "0" * 64


def make_shot(sequence: int = 1, start: int = 0, duration: int = 5000, **overrides) -> Shot:
    defaults = dict(
        id=format_shot_id(sequence),
        sequence_number=sequence,
        script_segment_ids=["SEG002"],
        narration_text="Bir cümle.",
        script_char_start=0,
        script_char_end=10,
        estimated_start_ms=start,
        estimated_end_ms=start + duration,
        estimated_duration_ms=duration,
        visual_purpose=VisualPurpose.ESTABLISHING,
        asset_type=AssetType.AI_STILL,
        source_strategy=SourceStrategy.GENERATE,
        setting="Almanya",
        historical_period=PERIOD,
    )
    defaults.update(overrides)
    return Shot(**defaults)


def make_manifest(shots: list[Shot]) -> ShotManifest:
    return ShotManifest(
        project_id="11111111-1111-1111-1111-111111111111",
        script_hash=HASH,
        channel_config_hash=HASH,
        character_registry_hash=HASH,
        planner_provider="mock",
        shots=shots,
    )


def test_shot_id_must_match_the_sequence_number():
    with pytest.raises(ValueError, match="does not match sequence_number"):
        make_shot(sequence=1, id="S007")


def test_duration_is_derived_when_omitted():
    shot = Shot(
        id="S001",
        sequence_number=1,
        script_segment_ids=["SEG002"],
        narration_text="x",
        script_char_start=0,
        script_char_end=1,
        estimated_start_ms=1000,
        estimated_end_ms=4000,
        visual_purpose=VisualPurpose.ESTABLISHING,
        asset_type=AssetType.AI_STILL,
        source_strategy=SourceStrategy.GENERATE,
        setting="x",
        historical_period=PERIOD,
    )
    assert shot.estimated_duration_ms == 3000


def test_inconsistent_duration_is_rejected():
    with pytest.raises(ValueError, match="inconsistent"):
        make_shot(start=0, duration=5000, estimated_end_ms=9999)


def test_zero_length_shot_is_rejected():
    with pytest.raises(ValueError, match=r"estimated_duration_ms|greater than 0"):
        make_shot(start=1000, estimated_end_ms=1000, estimated_duration_ms=0)


def test_shot_ending_before_it_starts_is_rejected():
    with pytest.raises(ValueError, match="estimated_end_ms must exceed"):
        make_shot(start=5000, estimated_end_ms=4000, estimated_duration_ms=1000)


def test_reuse_requires_a_source_shot():
    with pytest.raises(ValueError, match="REUSE requires"):
        make_shot(source_strategy=SourceStrategy.REUSE, asset_type=AssetType.REUSE_WITH_CROP)


def test_reuse_target_is_only_valid_with_the_reuse_strategy():
    with pytest.raises(ValueError, match="only valid with"):
        make_shot(sequence=2, reuse_of_shot_id="S001")


def test_a_shot_cannot_reuse_itself():
    with pytest.raises(ValueError, match="cannot reuse itself"):
        make_shot(
            source_strategy=SourceStrategy.REUSE,
            asset_type=AssetType.REUSE_WITH_CROP,
            reuse_of_shot_id="S001",
        )


def test_map_strategy_requires_a_map_asset_type():
    with pytest.raises(ValueError, match="MAP_RENDER requires"):
        make_shot(source_strategy=SourceStrategy.MAP_RENDER, asset_type=AssetType.AI_STILL)


def test_archive_shots_always_require_human_approval():
    with pytest.raises(ValueError, match="always require human approval"):
        make_shot(
            source_strategy=SourceStrategy.ARCHIVE_SEARCH,
            asset_type=AssetType.ARCHIVAL_DOCUMENT,
            requires_human_approval=False,
        )


def test_ai_video_requires_a_video_spec():
    with pytest.raises(ValueError, match="AI_VIDEO motion requires"):
        make_shot(motion_strategy=MotionStrategy.AI_VIDEO)


def test_only_generate_shots_are_generatable():
    assert make_shot().is_generatable
    assert not make_shot(
        source_strategy=SourceStrategy.MAP_RENDER, asset_type=AssetType.HISTORICAL_MAP
    ).is_generatable
    assert not make_shot(
        source_strategy=SourceStrategy.ARCHIVE_SEARCH,
        asset_type=AssetType.ARCHIVAL_DOCUMENT,
        requires_human_approval=True,
    ).is_generatable


# -- manifest ----------------------------------------------------------------------------------


def test_manifest_requires_contiguous_sequence_numbers():
    with pytest.raises(ValueError, match="contiguous"):
        make_manifest([make_shot(1), make_shot(3, start=5000)])


def test_manifest_requires_shots_to_abut_in_time():
    with pytest.raises(ValueError, match="must continue from"):
        make_manifest([make_shot(1, start=0), make_shot(2, start=9999)])


def test_manifest_total_duration_is_the_sum_of_shots():
    manifest = make_manifest([make_shot(1, start=0), make_shot(2, start=5000)])
    assert manifest.total_estimated_duration_ms == 10_000


def test_manifest_rejects_reuse_of_a_later_shot():
    shots = [
        make_shot(1, start=0),
        make_shot(
            2,
            start=5000,
            source_strategy=SourceStrategy.REUSE,
            asset_type=AssetType.REUSE_WITH_CROP,
            reuse_of_shot_id="S003",
        ),
        make_shot(3, start=10_000),
    ]
    with pytest.raises(ValueError, match=r"unknown shot|earlier shot"):
        make_manifest(shots)


def test_manifest_allows_reuse_of_an_earlier_shot():
    manifest = make_manifest(
        [
            make_shot(1, start=0),
            make_shot(
                2,
                start=5000,
                source_strategy=SourceStrategy.REUSE,
                asset_type=AssetType.REUSE_WITH_CROP,
                reuse_of_shot_id="S001",
                reuse_crop=CropSpec(x=0.1, y=0.1, width=0.5, height=0.5),
            ),
        ]
    )
    assert manifest.shot_by_id("S002").reuse_of_shot_id == "S001"


def test_generatable_shots_excludes_deferred_strategies():
    manifest = make_manifest(
        [
            make_shot(1, start=0),
            make_shot(
                2,
                start=5000,
                source_strategy=SourceStrategy.MAP_RENDER,
                asset_type=AssetType.HISTORICAL_MAP,
            ),
        ]
    )
    assert [s.id for s in manifest.generatable_shots] == ["S001"]


def test_crop_cannot_exceed_the_source_frame():
    with pytest.raises(ValueError, match="exceeds the right edge"):
        CropSpec(x=0.8, y=0.0, width=0.5, height=0.5)


def test_format_shot_id_pads_to_three_digits():
    assert format_shot_id(1) == "S001"
    assert format_shot_id(42) == "S042"
    assert format_shot_id(1234) == "S1234"
    with pytest.raises(ValueError, match=">= 1"):
        format_shot_id(0)


# -- licensing ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "allowed"),
    [
        (LicenseStatus.PUBLIC_DOMAIN, True),
        (LicenseStatus.CC0, True),
        (LicenseStatus.CC_BY, False),
        (LicenseStatus.RESTRICTED, False),
        (LicenseStatus.UNKNOWN, False),
    ],
)
def test_unknown_licence_is_never_auto_approved(status: LicenseStatus, allowed: bool):
    assert license_permits_auto_approval(status) is allowed


def test_archival_source_with_unknown_licence_cannot_auto_approve():
    source = AssetSource(
        origin=AssetOrigin.ARCHIVE,
        source_url="https://example.org/item/1",
        license_status=LicenseStatus.UNKNOWN,
    )
    assert source.may_auto_approve is False


def test_ai_generated_source_can_auto_approve():
    source = AssetSource(origin=AssetOrigin.AI_GENERATED, provider="mock")
    assert source.may_auto_approve is True


def test_archival_source_requires_a_url():
    with pytest.raises(ValueError, match="require source_url"):
        AssetSource(origin=AssetOrigin.ARCHIVE, license_status=LicenseStatus.PUBLIC_DOMAIN)


def test_cc_by_requires_attribution():
    with pytest.raises(ValueError, match="require attribution_text"):
        AssetSource(
            origin=AssetOrigin.ARCHIVE,
            source_url="https://example.org/item/1",
            license_status=LicenseStatus.CC_BY,
        )
