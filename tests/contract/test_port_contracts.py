"""Contract tests: every adapter must satisfy the Protocol it claims to implement.

These are the tests that make a future provider cheap to add — implement the port, add it here.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tarih_video_factory.adapters.local_storage import LocalStorage
from tarih_video_factory.adapters.mock.image_provider import MockImageProvider
from tarih_video_factory.adapters.mock.text_planner import MockTextPlanner
from tarih_video_factory.adapters.openai.image_provider import OpenAIImageProvider
from tarih_video_factory.adapters.openai.text_planner import OpenAITextPlanner
from tarih_video_factory.adapters.pillow_qa import PillowImageProcessor
from tarih_video_factory.adapters.static_review import StaticReviewRenderer
from tarih_video_factory.config import Settings
from tarih_video_factory.domain.enums import SegmentKind
from tarih_video_factory.domain.shot import CompiledPrompt, compute_prompt_hash
from tarih_video_factory.exceptions import PlanningError
from tarih_video_factory.ports.clock import Clock, FixedClock, SystemClock
from tarih_video_factory.ports.image_processing import ImageProcessor
from tarih_video_factory.ports.image_provider import (
    ImageEditRequest,
    ImageGenerationRequest,
    ImageProvider,
)
from tarih_video_factory.ports.review_renderer import ReviewRenderer
from tarih_video_factory.ports.storage import Storage
from tarih_video_factory.ports.text_planner import ShotPlanRequest, TextPlanner
from tarih_video_factory.ports.timeline_exporter import TimelineExporter

pytestmark = pytest.mark.contract


def make_prompt(text: str = "A scene.") -> CompiledPrompt:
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
        target_provider="mock",
    )


# -- structural conformance ---------------------------------------------------------------------


def test_mock_text_planner_satisfies_the_protocol():
    assert isinstance(MockTextPlanner(), TextPlanner)


def test_openai_text_planner_satisfies_the_protocol():
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert isinstance(OpenAITextPlanner(settings), TextPlanner)


def test_mock_image_provider_satisfies_the_protocol():
    assert isinstance(MockImageProvider(), ImageProvider)


def test_openai_image_provider_satisfies_the_protocol():
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert isinstance(OpenAIImageProvider(settings), ImageProvider)


def test_local_storage_satisfies_the_protocol(tmp_path: Path):
    assert isinstance(LocalStorage(tmp_path), Storage)


def test_pillow_processor_satisfies_the_protocol():
    assert isinstance(PillowImageProcessor(), ImageProcessor)


def test_static_renderer_satisfies_the_protocol():
    assert isinstance(StaticReviewRenderer(), ReviewRenderer)


def test_clocks_satisfy_the_protocol():
    assert isinstance(SystemClock(), Clock)
    assert isinstance(FixedClock(SystemClock().now()), Clock)


def test_csv_exporter_satisfies_the_timeline_protocol():
    from tarih_video_factory.exporters.csv_exporter import CsvTimelineExporter

    assert isinstance(CsvTimelineExporter(), TimelineExporter)


# -- behavioural conformance: TextPlanner ----------------------------------------------------------


@pytest.fixture
def plan_request(pipeline, reform_script) -> ShotPlanRequest:
    context = pipeline.init_project("kontrat")
    document = pipeline.ingest(context, reform_script)
    planning = context.channel.planning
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


def test_planner_reports_non_billable_metadata_and_health():
    planner = MockTextPlanner()
    assert planner.metadata.name == "mock"
    assert planner.metadata.is_billable is False
    assert planner.metadata.requires_credentials is False
    assert planner.health_check().healthy is True


def test_planner_returns_a_manifest_bound_to_the_request(plan_request: ShotPlanRequest):
    result = MockTextPlanner().plan(plan_request)
    manifest = result.manifest
    assert manifest.project_id == plan_request.project_id
    assert manifest.script_hash == plan_request.script.script_hash
    assert manifest.channel_config_hash == plan_request.channel_config_hash
    assert manifest.character_registry_hash == plan_request.character_registry_hash
    assert manifest.shots


def test_planner_narration_is_always_a_real_slice_of_the_script(plan_request: ShotPlanRequest):
    manifest = MockTextPlanner().plan(plan_request).manifest
    text = plan_request.script.normalized_text
    for shot in manifest.ordered_shots:
        assert " ".join(text[shot.script_char_start : shot.script_char_end].split()) == " ".join(
            shot.narration_text.split()
        )


def test_planner_links_only_to_existing_segments(plan_request: ShotPlanRequest):
    manifest = MockTextPlanner().plan(plan_request).manifest
    known = {segment.id for segment in plan_request.script.segments}
    for shot in manifest.ordered_shots:
        assert shot.script_segment_ids
        assert set(shot.script_segment_ids) <= known


def test_planner_respects_the_shot_ceiling(plan_request: ShotPlanRequest):
    capped = plan_request.model_copy(update={"max_shots": 3})
    manifest = MockTextPlanner().plan(capped).manifest
    assert len(manifest.shots) <= 3


def test_planner_is_deterministic(plan_request: ShotPlanRequest):
    first = MockTextPlanner().plan(plan_request).manifest
    second = MockTextPlanner().plan(plan_request).manifest
    assert [s.model_dump(exclude={"uid", "created_at", "updated_at"}) for s in first.shots] == [
        s.model_dump(exclude={"uid", "created_at", "updated_at"}) for s in second.shots
    ]


def test_planner_rejects_a_script_with_no_narration(plan_request: ShotPlanRequest):
    headings_only = [s for s in plan_request.script.segments if s.kind is SegmentKind.HEADING]
    assert headings_only, "the fixture is expected to contain a heading"
    script = plan_request.script.model_copy(update={"segments": headings_only})
    with pytest.raises(PlanningError, match="no narratable paragraphs"):
        MockTextPlanner().plan(plan_request.model_copy(update={"script": script}))


# -- behavioural conformance: ImageProvider --------------------------------------------------------


def test_image_provider_reports_capabilities_and_health():
    provider = MockImageProvider()
    assert provider.metadata.is_billable is False
    assert provider.health_check().healthy is True
    assert "png" in provider.capabilities.output_formats


def test_image_provider_returns_decodable_bytes_of_the_requested_size(tmp_path: Path):
    provider = MockImageProvider()
    result = provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=1920, height=1080)
    )
    assert result.mime_type == "image/png"
    path = tmp_path / "out.png"
    path.write_bytes(result.image_bytes)
    inspection = PillowImageProcessor().inspect(path)
    assert inspection.opened
    assert (inspection.width, inspection.height) == (1920, 1080)


def test_image_provider_is_deterministic_for_the_same_prompt():
    provider = MockImageProvider()
    request = ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=640, height=360)
    assert provider.generate(request).image_bytes == provider.generate(request).image_bytes


def test_image_provider_output_differs_for_different_prompts():
    provider = MockImageProvider()
    a = provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt("A"), width=640, height=360)
    )
    b = provider.generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt("B"), width=640, height=360)
    )
    assert a.image_bytes != b.image_bytes


def test_image_provider_never_invents_a_cost():
    result = MockImageProvider().generate(
        ImageGenerationRequest(shot_id="S001", prompt=make_prompt(), width=640, height=360)
    )
    assert result.cost_is_known is False
    assert result.cost_usd is None


def test_edit_is_refused_when_unsupported():
    provider = MockImageProvider()
    assert provider.capabilities.supports_edit is False
    with pytest.raises(NotImplementedError):
        provider.edit(
            ImageEditRequest(
                shot_id="S001",
                prompt=make_prompt(),
                base_image_path="x.png",
                width=640,
                height=360,
            )
        )


# -- behavioural conformance: Storage --------------------------------------------------------------


def test_storage_layout_is_pure(tmp_path: Path):
    storage = LocalStorage(tmp_path / "projects")
    layout = storage.layout("demo")
    assert not layout.root.exists(), "layout() must not touch the filesystem"


def test_storage_round_trips_bytes(tmp_path: Path):
    storage = LocalStorage(tmp_path / "projects")
    storage.create_project("demo")
    path = storage.layout("demo").originals_dir / "a.bin"
    storage.write_bytes(path, b"\x89PNG")
    assert storage.read_bytes(path) == b"\x89PNG"


def test_storage_versions_never_collide(tmp_path: Path):
    storage = LocalStorage(tmp_path / "projects")
    storage.create_project("demo")
    seen = set()
    for _ in range(5):
        version = storage.next_asset_version("demo", "S001")
        assert version not in seen
        seen.add(version)
        storage.write_bytes(storage.original_asset_path("demo", "S001", version, "mock"), b"x")
