"""OpenAI adapter tests.

Two groups:

* **Offline** (run always) — configuration gates, request shaping and response decoding against
  a stub client. No network, no credentials, no cost.
* **Live** (``@pytest.mark.openai``) — deselected by the default ``addopts``. They run only with
  ``TVF_RUN_OPENAI_TESTS=1`` *and* real credentials, and never in CI.
"""

from __future__ import annotations

import base64
import io
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from tarih_video_factory.adapters.openai.image_provider import (
    DEFAULT_SIZE,
    SUPPORTED_SIZES,
    OpenAIImageProvider,
)
from tarih_video_factory.adapters.openai.text_planner import OpenAITextPlanner, ShotPlanDraft
from tarih_video_factory.config import Settings
from tarih_video_factory.domain.shot import CompiledPrompt, compute_prompt_hash
from tarih_video_factory.exceptions import ConfigurationError, PlanningError, ProviderError
from tarih_video_factory.ports.image_provider import ImageGenerationRequest


def settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        openai_api_key="sk-test-not-a-real-key-0000000000",
        openai_enable_image_generation=True,
        openai_max_retries=0,
        planner_max_attempts=2,
    )
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def make_prompt(text: str = "A scene in Wittenberg, 1517.") -> CompiledPrompt:
    return CompiledPrompt(
        canonical_prompt=text,
        provider_prompt=text,
        negative_constraints=[],
        reference_image_paths=[],
        prompt_hash=compute_prompt_hash(
            prompt_version="p1",
            canonical_prompt=text,
            negative_constraints=[],
            reference_image_paths=[],
        ),
        target_provider="openai",
    )


def png_bytes(size=(1536, 1024)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (20, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


# ---------------------------------------------------------------------------------------------
# Offline: configuration gates
# ---------------------------------------------------------------------------------------------


def test_image_generation_is_refused_without_the_spend_gate():
    provider = OpenAIImageProvider(settings(openai_enable_image_generation=False))
    assert provider.health_check().healthy is False
    with pytest.raises(ConfigurationError, match="OPENAI_ENABLE_IMAGE_GENERATION"):
        provider.generate(
            ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
        )


def test_health_check_reports_missing_credentials():
    provider = OpenAIImageProvider(settings(openai_api_key=None))
    health = provider.health_check()
    assert health.healthy is False
    assert "OPENAI_API_KEY" in health.detail


def test_planner_health_check_never_calls_the_api():
    planner = OpenAITextPlanner(settings(openai_api_key=None))
    assert planner.health_check().healthy is False


def test_models_are_configurable_not_hardcoded():
    configured = settings(openai_text_model="my-text-model", openai_image_model="my-image-model")
    assert OpenAITextPlanner(configured).metadata.model == "my-text-model"
    assert OpenAIImageProvider(configured).metadata.model == "my-image-model"


def test_unsupported_image_size_is_rejected():
    with pytest.raises(ConfigurationError, match="unsupported image size"):
        OpenAIImageProvider(settings(), size="1920x1080")


def test_default_size_is_a_supported_landscape_size():
    assert DEFAULT_SIZE in SUPPORTED_SIZES
    width, height = (int(part) for part in DEFAULT_SIZE.split("x"))
    assert width > height


def test_providers_declare_themselves_billable():
    assert OpenAIImageProvider(settings()).metadata.is_billable is True
    assert OpenAITextPlanner(settings()).metadata.is_billable is True


# ---------------------------------------------------------------------------------------------
# Offline: request shaping and response decoding, against a stub client
# ---------------------------------------------------------------------------------------------


class StubImages:
    def __init__(self, response, recorder: dict) -> None:
        self._response = response
        self._recorder = recorder

    def generate(self, **kwargs):
        self._recorder["generate"] = kwargs
        if isinstance(self._response, Exception):
            raise self._response
        return self._response

    def edit(self, **kwargs):
        self._recorder["edit"] = kwargs
        return self._response


class StubClient:
    def __init__(self, response) -> None:
        self.calls: dict = {}
        self.images = StubImages(response, self.calls)


def image_response(payload: bytes | None = None, *, revised: str | None = None):
    encoded = base64.b64encode(payload or png_bytes()).decode("ascii")
    return SimpleNamespace(
        id="req_123",
        data=[SimpleNamespace(b64_json=encoded, revised_prompt=revised)],
        usage=SimpleNamespace(input_tokens=11, output_tokens=22),
    )


def test_generate_sends_the_provider_prompt_and_configured_size():
    client = StubClient(image_response())
    provider = OpenAIImageProvider(settings(), client=client)
    prompt = make_prompt("Wittenberg, 1517.")

    provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=prompt, width=1920, height=1080)
    )

    sent = client.calls["generate"]
    assert sent["prompt"] == prompt.provider_prompt
    assert sent["size"] == DEFAULT_SIZE
    assert sent["n"] == 1
    assert sent["model"] == "gpt-image-2"


def test_generate_decodes_base64_and_reports_native_size():
    provider = OpenAIImageProvider(settings(), client=StubClient(image_response()))
    result = provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
    )

    assert result.image_bytes.startswith(b"\x89PNG")
    assert (result.width, result.height) == (1536, 1024)
    assert result.request_id == "req_123"
    assert result.input_tokens == 11


def test_cost_is_never_invented():
    provider = OpenAIImageProvider(settings(), client=StubClient(image_response()))
    result = provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
    )
    assert result.cost_is_known is False
    assert result.cost_usd is None


def test_a_url_only_response_is_a_clear_error():
    response = SimpleNamespace(
        id="req_1", data=[SimpleNamespace(b64_json=None, url="https://example.com/x.png")]
    )
    provider = OpenAIImageProvider(settings(), client=StubClient(response))
    with pytest.raises(ProviderError, match="base64"):
        provider.generate(
            ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
        )


def test_an_empty_response_is_a_clear_error():
    provider = OpenAIImageProvider(settings(), client=StubClient(SimpleNamespace(id="r", data=[])))
    with pytest.raises(ProviderError, match="no data"):
        provider.generate(
            ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
        )


def test_a_missing_reference_image_is_reported_before_any_call(tmp_path):
    client = StubClient(image_response())
    provider = OpenAIImageProvider(settings(), client=client)
    with pytest.raises(ProviderError, match="reference image not found"):
        provider.generate(
            ImageGenerationRequest(
                shot_id="S001",
                prompt=make_prompt(),
                width=1920,
                height=1080,
                reference_image_paths=[str(tmp_path / "missing.png")],
            )
        )
    assert client.calls == {}, "no request may be sent when a reference is missing"


def test_reference_images_route_to_the_edit_endpoint(tmp_path):
    reference = tmp_path / "luther.png"
    reference.write_bytes(png_bytes((64, 64)))
    client = StubClient(image_response())
    provider = OpenAIImageProvider(settings(), client=client)

    provider.generate(
        ImageGenerationRequest(
            shot_id="S001",
            prompt=make_prompt(),
            width=1920,
            height=1080,
            reference_image_paths=[str(reference)],
        )
    )

    assert "edit" in client.calls
    assert "generate" not in client.calls
    assert len(client.calls["edit"]["image"]) == 1


# -- planner --------------------------------------------------------------------------------------


class StubResponses:
    def __init__(self, *parsed) -> None:
        self._parsed = list(parsed)
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        value = self._parsed.pop(0)
        if isinstance(value, Exception):
            raise value
        return SimpleNamespace(
            id="resp_1",
            output_parsed=value,
            usage=SimpleNamespace(input_tokens=100, output_tokens=200),
        )


class StubPlannerClient:
    def __init__(self, *parsed) -> None:
        self.responses = StubResponses(*parsed)


@pytest.fixture
def plan_request(pipeline, reform_script):
    context = pipeline.projects.create("openai-plan", example="reform")
    document = pipeline.ingest(context, reform_script)
    context = pipeline.projects.open("openai-plan")
    planning = context.channel.planning

    from tarih_video_factory.ports.text_planner import ShotPlanRequest

    return ShotPlanRequest(
        project_id=context.project.id,
        script=document,
        channel=context.channel,
        characters=context.characters,
        channel_config_hash=context.channel_config_hash,
        character_registry_hash=context.character_registry_hash,
        target_shot_seconds=planning.target_shot_seconds,
        min_shot_seconds=planning.min_shot_seconds,
        max_shot_seconds=planning.max_shot_seconds,
        max_shots=planning.max_shots,
    )


def draft_shot(start: int, end: int, **overrides) -> dict:
    payload = dict(
        segment_ids=["SEG002"],
        narration_char_start=start,
        narration_char_end=end,
        visual_purpose="ESTABLISHING",
        asset_type="AI_STILL",
        source_strategy="GENERATE",
        characters=[],
        setting="Almanya",
        period_label="1517",
        year_start=1517,
        year_end=1517,
        region="Almanya",
        historical_constraints=[],
        composition_framing="wide",
        composition_depth=None,
        primary_focal_elements=1,
        camera_shot_size="wide",
        camera_angle="eye level",
        camera_lens=None,
        lighting_key="soft",
        lighting_mood="solemn",
        motion_strategy="STATIC",
        video_motion_description=None,
        video_duration_seconds=None,
        video_justification=None,
        reuse_of_shot_index=None,
        requires_human_approval=False,
        visual_direction_notes=[],
    )
    payload.update(overrides)
    return payload


def test_planner_slices_narration_from_the_script_not_the_model(plan_request):
    paragraphs = plan_request.script.narration_segments
    draft = ShotPlanDraft(
        editorial_rationale="Kısa gerekçe.",
        shots=[
            draft_shot(paragraphs[0].char_start, paragraphs[0].char_end),
            draft_shot(paragraphs[1].char_start, paragraphs[-1].char_end),
        ],
    )
    planner = OpenAITextPlanner(settings(), client=StubPlannerClient(draft))
    manifest = planner.plan(plan_request).manifest

    text = plan_request.script.normalized_text
    for shot in manifest.ordered_shots:
        assert shot.narration_text == text[shot.script_char_start : shot.script_char_end].strip()


def test_planner_rejects_ranges_outside_the_script(plan_request):
    draft = ShotPlanDraft(editorial_rationale="x", shots=[draft_shot(0, 10_000_000)])
    planner = OpenAITextPlanner(settings(planner_max_attempts=1), client=StubPlannerClient(draft))
    with pytest.raises(PlanningError, match="did not return a valid plan"):
        planner.plan(plan_request)


def test_planner_rejects_overlapping_ranges(plan_request):
    paragraphs = plan_request.script.narration_segments
    draft = ShotPlanDraft(
        editorial_rationale="x",
        shots=[
            draft_shot(paragraphs[0].char_start, paragraphs[2].char_end),
            draft_shot(paragraphs[1].char_start, paragraphs[3].char_end),
        ],
    )
    planner = OpenAITextPlanner(settings(planner_max_attempts=1), client=StubPlannerClient(draft))
    with pytest.raises(PlanningError):
        planner.plan(plan_request)


def test_planner_rejects_unknown_segment_ids(plan_request):
    paragraphs = plan_request.script.narration_segments
    draft = ShotPlanDraft(
        editorial_rationale="x",
        shots=[
            draft_shot(paragraphs[0].char_start, paragraphs[-1].char_end, segment_ids=["SEG999"])
        ],
    )
    planner = OpenAITextPlanner(settings(planner_max_attempts=1), client=StubPlannerClient(draft))
    with pytest.raises(PlanningError):
        planner.plan(plan_request)


def test_planner_retries_once_then_succeeds(plan_request):
    paragraphs = plan_request.script.narration_segments
    bad = ShotPlanDraft(editorial_rationale="x", shots=[draft_shot(0, 10_000_000)])
    good = ShotPlanDraft(
        editorial_rationale="Kısa gerekçe.",
        shots=[draft_shot(paragraphs[0].char_start, paragraphs[-1].char_end)],
    )
    client = StubPlannerClient(bad, good)
    planner = OpenAITextPlanner(settings(planner_max_attempts=2), client=client)

    result = planner.plan(plan_request)
    assert result.usage.attempts == 2
    assert len(client.responses.calls) == 2
    # The retry must carry a corrective instruction rather than repeat the request verbatim.
    assert len(client.responses.calls[1]["input"]) == 3


def test_planner_fails_hard_after_the_bounded_retries(plan_request):
    bad = ShotPlanDraft(editorial_rationale="x", shots=[draft_shot(0, 10_000_000)])
    planner = OpenAITextPlanner(
        settings(planner_max_attempts=2), client=StubPlannerClient(bad, bad)
    )
    with pytest.raises(PlanningError, match="after 2 attempts"):
        planner.plan(plan_request)


def test_planner_uses_strict_structured_output(plan_request):
    paragraphs = plan_request.script.narration_segments
    draft = ShotPlanDraft(
        editorial_rationale="x",
        shots=[draft_shot(paragraphs[0].char_start, paragraphs[-1].char_end)],
    )
    client = StubPlannerClient(draft)
    OpenAITextPlanner(settings(), client=client).plan(plan_request)

    call = client.responses.calls[0]
    assert call["text_format"] is ShotPlanDraft
    assert [message["role"] for message in call["input"]] == ["system", "user"]


def test_planner_records_token_usage(plan_request):
    paragraphs = plan_request.script.narration_segments
    draft = ShotPlanDraft(
        editorial_rationale="x",
        shots=[draft_shot(paragraphs[0].char_start, paragraphs[-1].char_end)],
    )
    result = OpenAITextPlanner(settings(), client=StubPlannerClient(draft)).plan(plan_request)
    assert result.usage.input_tokens == 100
    assert result.usage.output_tokens == 200


# ---------------------------------------------------------------------------------------------
# Live: never run by default
# ---------------------------------------------------------------------------------------------

live = pytest.mark.skipif(
    os.environ.get("TVF_RUN_OPENAI_TESTS") != "1" or not os.environ.get("OPENAI_API_KEY"),
    reason="live OpenAI tests need TVF_RUN_OPENAI_TESTS=1 and OPENAI_API_KEY",
)


@pytest.mark.openai
@live
def test_live_text_planner_is_reachable():
    """Smoke test against the real Responses API. Costs money."""
    planner = OpenAITextPlanner(Settings())
    assert planner.health_check().healthy is True


@pytest.mark.openai
@live
def test_live_image_generation_is_gated_by_configuration():
    """Confirms the spend gate is honoured against real settings. Makes no image call."""
    configured = Settings()
    provider = OpenAIImageProvider(configured)
    if not configured.openai_enable_image_generation:
        assert provider.health_check().healthy is False
    else:
        assert provider.health_check().healthy is True
