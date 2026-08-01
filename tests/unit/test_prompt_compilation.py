"""Prompt compilation: determinism, configuration-driven content, contradiction suppression."""

from __future__ import annotations

import pytest

from tarih_video_factory.application.container import ProviderChoice
from tarih_video_factory.application.services.prompt_compilation_service import (
    PromptCompilationService,
)
from tarih_video_factory.domain.enums import AssetType, SourceStrategy, VisualPurpose
from tarih_video_factory.domain.shot import (
    CURRENT_PROMPT_VERSION,
    CompiledPrompt,
    HistoricalPeriod,
    Shot,
    compute_prompt_hash,
)
from tarih_video_factory.exceptions import PromptCompilationError
from tarih_video_factory.ports.image_provider import ImageProviderCapabilities

CAPABILITIES = ImageProviderCapabilities(
    supports_reference_images=True,
    max_reference_images=4,
    supports_negative_prompt=False,
)


def make_shot(**overrides) -> Shot:
    defaults = dict(
        id="S001",
        sequence_number=1,
        script_segment_ids=["SEG002"],
        narration_text="Bir cümle.",
        script_char_start=0,
        script_char_end=10,
        estimated_start_ms=0,
        estimated_end_ms=5000,
        estimated_duration_ms=5000,
        visual_purpose=VisualPurpose.CHARACTER_FOCUS,
        asset_type=AssetType.PORTRAIT,
        source_strategy=SourceStrategy.GENERATE,
        setting="Wittenberg",
        historical_period=HistoricalPeriod(label="1517", year_start=1517, year_end=1517),
    )
    defaults.update(overrides)
    return Shot(**defaults)


@pytest.fixture
def context(pipeline, reform_script):
    # Seeded from the Reform example so the character registry is populated.
    ctx = pipeline.projects.create("prompt", example="reform")
    pipeline.ingest(ctx, reform_script)
    return pipeline.projects.open("prompt")


@pytest.fixture
def compiler() -> PromptCompilationService:
    return PromptCompilationService()


# -- determinism ---------------------------------------------------------------------------


def test_prompt_hash_is_deterministic(context, compiler):
    first = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    second = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    assert first.prompt_hash == second.prompt_hash
    assert first.canonical_prompt == second.canonical_prompt


def test_prompt_hash_ignores_constraint_ordering():
    a = compute_prompt_hash(
        prompt_version="p1",
        canonical_prompt="scene",
        negative_constraints=["no text", "no logo"],
        reference_image_paths=["b.png", "a.png"],
    )
    b = compute_prompt_hash(
        prompt_version="p1",
        canonical_prompt="scene",
        negative_constraints=["no logo", "no text"],
        reference_image_paths=["a.png", "b.png"],
    )
    assert a == b


def test_prompt_hash_changes_with_content():
    base = dict(
        prompt_version="p1",
        canonical_prompt="scene",
        negative_constraints=["no text"],
        reference_image_paths=[],
    )
    assert compute_prompt_hash(**base) != compute_prompt_hash(**{**base, "canonical_prompt": "x"})
    assert compute_prompt_hash(**base) != compute_prompt_hash(**{**base, "prompt_version": "p2"})
    assert compute_prompt_hash(**base) != compute_prompt_hash(
        **{**base, "negative_constraints": ["no text", "no logo"]}
    )


def test_prompt_hash_changes_when_the_shot_changes(context, compiler):
    a = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    b = compiler.compile_shot(
        context,
        make_shot(setting="Mainz"),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert a.prompt_hash != b.prompt_hash


def test_compiled_prompt_rejects_a_tampered_hash(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    tampered = prompt.model_dump(mode="python")
    tampered["canonical_prompt"] = "something else entirely"
    with pytest.raises(ValueError, match="prompt_hash"):
        CompiledPrompt.model_validate(tampered)


# -- configuration drives the content ---------------------------------------------------------


def test_prompt_reflects_channel_style(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    assert "oil-painting" in prompt.canonical_prompt
    assert "dark navy" in prompt.canonical_prompt
    assert "warm gold" in prompt.canonical_prompt
    assert "8% edge-safe margin" in prompt.canonical_prompt


def test_prompt_version_is_recorded(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    assert prompt.prompt_version == CURRENT_PROMPT_VERSION


def test_turkish_proper_nouns_survive_into_the_english_prompt(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(characters=["martin_luther"], setting="Wittenberg Üniversitesi"),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "Martin Luther" in prompt.canonical_prompt
    assert "Wittenberg Üniversitesi" in prompt.canonical_prompt
    assert "1517" in prompt.canonical_prompt


def test_character_variant_and_age_come_from_the_registry(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(characters=["martin_luther"]),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "Augustinian friar's habit" in prompt.canonical_prompt
    assert "approximately 34 years old in 1517" in prompt.canonical_prompt


def test_later_scene_selects_the_later_variant(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(
            characters=["martin_luther"],
            historical_period=HistoricalPeriod(label="1530", year_start=1530, year_end=1530),
        ),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "Schaube" in prompt.canonical_prompt
    assert "Augustinian" not in prompt.canonical_prompt


def test_missing_variant_for_the_scene_year_is_an_error(context, compiler):
    with pytest.raises(PromptCompilationError, match="no appearance variant"):
        compiler.compile_shot(
            context,
            make_shot(
                characters=["martin_luther"],
                historical_period=HistoricalPeriod(label="1490", year_start=1490, year_end=1490),
            ),
            capabilities=CAPABILITIES,
            target_provider="mock",
        )


def test_unknown_character_is_an_error(context, compiler):
    with pytest.raises(PromptCompilationError, match="not in the registry"):
        compiler.compile_shot(
            context,
            make_shot(characters=["nobody_at_all"]),
            capabilities=CAPABILITIES,
            target_provider="mock",
        )


def test_unapproved_character_forces_human_approval(context, compiler):
    shot = make_shot(characters=["martin_luther"])
    compiler.compile_shot(context, shot, capabilities=CAPABILITIES, target_provider="mock")
    assert shot.requires_human_approval is True


# -- negative constraints -----------------------------------------------------------------------


def test_channel_prohibitions_become_negative_constraints(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    for expected in (
        "no modern objects",
        "no modern national flags",
        "no modern political borders",
        "no watermark",
        "no collage layout",
        "no split screen",
        "no duplicated figures",
    ):
        assert expected in prompt.negative_constraints


def test_no_text_constraints_apply_to_ordinary_scenes(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(asset_type=AssetType.AI_STILL),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "no text" in prompt.negative_constraints
    assert "no garbled writing" in prompt.negative_constraints


def test_no_text_constraints_are_suppressed_for_a_text_card(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(asset_type=AssetType.TEXT_CARD),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "no text" not in prompt.negative_constraints
    assert "no lettering" not in prompt.negative_constraints


def test_requested_turkish_on_screen_text_suppresses_the_text_ban(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(asset_type=AssetType.AI_STILL, on_screen_text="Doksan Beş Tez"),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "no text" not in prompt.negative_constraints
    assert "Doksan Beş Tez" in prompt.canonical_prompt


def test_character_prohibited_traits_are_merged_in(context, compiler):
    prompt = compiler.compile_shot(
        context,
        make_shot(characters=["martin_luther"]),
        capabilities=CAPABILITIES,
        target_provider="mock",
    )
    assert "no modern eyeglasses" in prompt.negative_constraints


def test_negatives_are_sorted_and_deduplicated(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    assert prompt.negative_constraints == sorted(set(prompt.negative_constraints))


# -- provider adaptation ---------------------------------------------------------------------


def test_negatives_are_folded_in_when_the_provider_has_no_negative_field(context, compiler):
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=CAPABILITIES, target_provider="mock"
    )
    assert prompt.provider_prompt.startswith(prompt.canonical_prompt)
    assert "Avoid:" in prompt.provider_prompt


def test_provider_prompt_equals_canonical_when_negatives_are_native(context, compiler):
    capabilities = CAPABILITIES.model_copy(update={"supports_negative_prompt": True})
    prompt = compiler.compile_shot(
        context, make_shot(), capabilities=capabilities, target_provider="mock"
    )
    assert prompt.provider_prompt == prompt.canonical_prompt


def test_reference_images_are_omitted_when_unsupported(context, compiler):
    capabilities = CAPABILITIES.model_copy(update={"supports_reference_images": False})
    prompt = compiler.compile_shot(
        context,
        make_shot(characters=["martin_luther"]),
        capabilities=capabilities,
        target_provider="mock",
    )
    assert prompt.reference_image_paths == []


def test_reference_images_are_capped_by_the_provider_limit(context, compiler):
    capabilities = CAPABILITIES.model_copy(update={"max_reference_images": 0})
    prompt = compiler.compile_shot(
        context,
        make_shot(characters=["martin_luther"]),
        capabilities=capabilities,
        target_provider="mock",
    )
    assert prompt.reference_image_paths == []


def test_non_generatable_shots_get_no_prompt(context, compiler, pipeline):
    _, manifest = pipeline.plan(context, text_provider=ProviderChoice.MOCK)
    compiled = compiler.compile_manifest(
        context, manifest, capabilities=CAPABILITIES, target_provider="mock"
    )
    for shot in compiled.ordered_shots:
        if shot.source_strategy is SourceStrategy.GENERATE:
            assert shot.prompt is not None
        else:
            assert shot.prompt is None, f"{shot.id} must not be sent to an image model"
