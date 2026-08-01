"""End-to-end pipeline behaviour against the mock providers."""

from __future__ import annotations

import csv
import io
import itertools
from pathlib import Path

import orjson
import pytest

from tarih_video_factory.application.container import Container, ProviderChoice
from tarih_video_factory.application.pipeline import Pipeline
from tarih_video_factory.domain.enums import (
    ApprovalStatus,
    AssetStatus,
    QAStatus,
    SourceStrategy,
    WorkflowStatus,
)
from tarih_video_factory.exceptions import GenerationError, ProviderError, ReviewError
from tarih_video_factory.exporters.csv_exporter import CSV_COLUMNS
from tarih_video_factory.ports.image_provider import (
    ImageGenerationRequest,
    ImageGenerationResult,
    ImageProviderCapabilities,
)
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

pytestmark = pytest.mark.integration


@pytest.fixture
def built(pipeline: Pipeline):
    """A fully built Reform project."""
    report = pipeline.build("reform")
    return pipeline, report


# -- the whole slice ------------------------------------------------------------------------------


def test_build_produces_every_documented_artifact(built):
    pipeline, report = built
    root = pipeline.projects.open("reform").layout.root

    for relative in (
        "planning/script_document.json",
        "planning/shot_manifest.json",
        "planning/shot_manifest.schema.json",
        "prompts/compiled_prompts.json",
        "review/review.html",
        "review/review_decisions.json",
        "review/edit_plan.html",
        "exports/shot_manifest.json",
        "exports/shot_list.csv",
        "exports/qa_report.json",
        "project.db",
    ):
        assert (root / relative).is_file(), relative

    assert report.shot_count >= 8
    assert report.export is not None


def test_build_reaches_the_exported_state(built):
    pipeline, _ = built
    assert pipeline.projects.open("reform").project.status is WorkflowStatus.EXPORTED


def test_every_shot_links_to_real_segments_with_timing_and_a_type(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    document = pipeline.ingest_service.load(context)
    assert manifest and document

    known = {segment.id for segment in document.segments}
    for shot in manifest.ordered_shots:
        assert shot.script_segment_ids
        assert set(shot.script_segment_ids) <= known
        assert shot.estimated_duration_ms > 0
        assert shot.asset_type is not None
        expected = document.normalized_text[shot.script_char_start : shot.script_char_end]
        assert " ".join(expected.split()) == " ".join(shot.narration_text.split())


def test_shot_timings_are_contiguous_and_sum_to_the_total(built):
    pipeline, _ = built
    manifest = pipeline.planning.load(pipeline.projects.open("reform"))
    assert manifest

    assert manifest.ordered_shots[0].estimated_start_ms == 0
    total = sum(shot.estimated_duration_ms for shot in manifest.shots)
    assert manifest.total_estimated_duration_ms == total
    assert manifest.ordered_shots[-1].estimated_end_ms == total


def test_generated_images_are_valid_pngs_at_delivery_resolution(built, container: Container):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    from tarih_video_factory.db.repositories import AssetRepository
    from tarih_video_factory.db.session import session_scope

    with session_scope(context.engine) as session:
        assets = AssetRepository(session).list_for_project(context.project.id)

    ready = [a for a in assets if a.status is AssetStatus.READY]
    assert ready, "the mock provider should have produced assets"
    for asset in ready:
        inspection = container.image_processor.inspect(context.layout.root / asset.delivery_path)
        assert inspection.opened, asset.delivery_path
        assert (inspection.width, inspection.height) == (1920, 1080)
        assert inspection.image_format == "PNG"


def test_qa_passes_and_records_a_result_for_every_shot(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    results = pipeline.qa.load(context)
    manifest = pipeline.planning.load(context)
    assert manifest

    assert report.qa_failures == 0
    assert {r.shot_id for r in results} == {s.id for s in manifest.shots}


def test_deferred_strategies_are_never_generated(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    for shot in manifest.ordered_shots:
        if shot.source_strategy is SourceStrategy.GENERATE:
            continue
        assert shot.id in report.generation.deferred
        assert shot.prompt is None
        assert shot.qa_status is QAStatus.SKIPPED


def test_archive_and_map_shots_require_a_human(built):
    pipeline, _ = built
    manifest = pipeline.planning.load(pipeline.projects.open("reform"))
    assert manifest

    deferred = [
        s
        for s in manifest.ordered_shots
        if s.source_strategy in {SourceStrategy.ARCHIVE_SEARCH, SourceStrategy.MAP_RENDER}
    ]
    assert deferred, "the Reform fixture is expected to plan archival and map shots"
    for shot in deferred:
        assert shot.requires_human_approval is True
        assert shot.approval_status is ApprovalStatus.MANUAL_REPLACEMENT_REQUIRED


def test_reform_plan_demonstrates_every_source_strategy_in_scope(built):
    pipeline, _ = built
    manifest = pipeline.planning.load(pipeline.projects.open("reform"))
    assert manifest

    strategies = {s.source_strategy for s in manifest.shots}
    assert SourceStrategy.GENERATE in strategies
    assert SourceStrategy.ARCHIVE_SEARCH in strategies
    assert SourceStrategy.MAP_RENDER in strategies
    assert SourceStrategy.REUSE in strategies

    reuse = next(s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.REUSE)
    source = manifest.shot_by_id(reuse.reuse_of_shot_id)
    assert source is not None
    assert source.sequence_number < reuse.sequence_number
    assert reuse.reuse_crop is not None


# -- idempotency and forcing -----------------------------------------------------------------------


def test_rerunning_regenerates_nothing(built):
    pipeline, first = built
    second = pipeline.build("reform")

    assert first.generation.generated
    assert second.generation.generated == []
    assert set(second.generation.reused) == set(first.generation.generated)


def test_rerunning_leaves_the_files_untouched(built):
    pipeline = built[0]
    root = pipeline.projects.open("reform").layout.root
    originals = sorted((root / "assets" / "originals").iterdir())
    fingerprint = {p.name: (p.stat().st_size, p.read_bytes()) for p in originals}

    pipeline.build("reform")

    after = sorted((root / "assets" / "originals").iterdir())
    assert [p.name for p in after] == [p.name for p in originals]
    for path in after:
        assert (path.stat().st_size, path.read_bytes()) == fingerprint[path.name]


def test_force_creates_a_new_version_and_keeps_the_old_one(built):
    pipeline = built[0]
    root = pipeline.projects.open("reform").layout.root
    before = {p.name for p in (root / "assets" / "originals").iterdir()}

    second = pipeline.build("reform", force=True)
    after = {p.name for p in (root / "assets" / "originals").iterdir()}

    assert second.generation.generated
    assert before < after, "forcing must add files, not replace them"
    assert any("_v002_" in name for name in after)
    assert all(name in after for name in before), "v001 files must survive"


def test_force_never_overwrites_an_approved_asset(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    target = next(s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.GENERATE)
    decisions = context.layout.review_dir / "review_decisions.json"
    decisions.write_bytes(orjson.dumps({target.id: {"decision": "APPROVED", "comment": "iyi"}}))
    pipeline.import_decisions(context, manifest, decisions)

    approved_file = context.layout.originals_dir / f"{target.id}_v001_mock_original.png"
    fingerprint = approved_file.read_bytes()

    pipeline.build("reform", force=True)

    assert approved_file.read_bytes() == fingerprint
    assert (context.layout.originals_dir / f"{target.id}_v002_mock_original.png").is_file()


def test_changing_the_script_invalidates_the_plan(pipeline, tmp_path: Path, reform_script: Path):
    pipeline.build("reform")
    context = pipeline.projects.open("reform")
    first = pipeline.planning.load(context)
    assert first

    altered = tmp_path / "altered.md"
    altered.write_text(
        reform_script.read_text(encoding="utf-8") + "\n\nSon bir paragraf daha eklendi.\n",
        encoding="utf-8",
    )
    pipeline.build("reform", script_path=altered)

    second = pipeline.planning.load(pipeline.projects.open("reform"))
    assert second
    assert second.script_hash != first.script_hash
    assert second.version > first.version


# -- failure handling ------------------------------------------------------------------------------


class FailingImageProvider:
    """An image provider that always fails, to prove no half-finished asset survives."""

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="failing", model="none", is_billable=False)

    @property
    def capabilities(self) -> ImageProviderCapabilities:
        return ImageProviderCapabilities()

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(healthy=True)

    def generate(self, request: ImageGenerationRequest) -> ImageGenerationResult:
        raise ProviderError("sağlayıcı hatası", provider="failing", model="none")

    def edit(self, request):
        raise NotImplementedError


def test_a_failed_generation_never_produces_a_ready_asset(pipeline: Pipeline):
    context = pipeline.init_project("basarisiz")
    pipeline.ingest(context, pipeline._settings.examples_root / "reform" / "input" / "script.md")
    context = pipeline.projects.open("basarisiz")
    context, manifest = pipeline.plan(context, text_provider=ProviderChoice.MOCK)
    manifest = pipeline.compile_prompts(context, manifest, image_provider=ProviderChoice.MOCK)

    from uuid import uuid4

    outcome = pipeline.generation.generate(
        context, manifest, FailingImageProvider(), run_id=uuid4()
    )

    assert outcome.has_failures
    assert outcome.generated == []

    from tarih_video_factory.db.repositories import AssetRepository
    from tarih_video_factory.db.session import session_scope

    with session_scope(context.engine) as session:
        assets = AssetRepository(session).list_for_project(context.project.id)

    assert assets, "a failed attempt should still be recorded"
    assert all(a.status is AssetStatus.FAILED for a in assets)
    assert all(a.error_code for a in assets)
    assert not list(context.layout.delivery_dir.iterdir())


def test_generation_without_compiled_prompts_fails_clearly(pipeline: Pipeline):
    context = pipeline.init_project("promptsuz")
    pipeline.ingest(context, pipeline._settings.examples_root / "reform" / "input" / "script.md")
    context = pipeline.projects.open("promptsuz")
    context, manifest = pipeline.plan(context, text_provider=ProviderChoice.MOCK)

    from uuid import uuid4

    with pytest.raises(GenerationError, match="compile-prompts"):
        pipeline.generation.generate(context, manifest, _MockProviderFactory(), run_id=uuid4())


class _MockProviderFactory:
    """Minimal stand-in so the missing-prompt guard is reached before any call."""

    @property
    def metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="mock")

    @property
    def capabilities(self) -> ImageProviderCapabilities:
        return ImageProviderCapabilities()

    def health_check(self) -> ProviderHealth:
        return ProviderHealth(healthy=True)

    def generate(self, request: ImageGenerationRequest) -> ImageGenerationResult:
        raise AssertionError("must not be called")

    def edit(self, request):
        raise NotImplementedError


# -- dry run ---------------------------------------------------------------------------------------


def test_dry_run_plans_and_compiles_but_generates_nothing(pipeline: Pipeline):
    report = pipeline.build("reform", dry_run=True)
    context = pipeline.projects.open("reform")

    assert report.generation.generated == []
    assert report.generation.skipped_dry_run
    assert not list(context.layout.originals_dir.iterdir())

    manifest = pipeline.planning.load(context)
    assert manifest
    assert any(shot.prompt is not None for shot in manifest.shots)


# -- decisions -------------------------------------------------------------------------------------


def test_decisions_round_trip(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    path = context.layout.review_dir / "review_decisions.json"
    payload = orjson.loads(path.read_bytes())
    assert set(payload) == {s.id for s in manifest.shots}

    payload["S001"] = {"decision": "APPROVED", "comment": "iyi görünüyor"}
    payload["S002"] = {"decision": "REGENERATE", "comment": "Luther daha genç olmalı."}
    path.write_bytes(orjson.dumps(payload))

    imported = pipeline.import_decisions(context, manifest, path)
    assert imported.applied["S001"] is ApprovalStatus.APPROVED
    assert imported.applied["S002"] is ApprovalStatus.REGENERATE

    reloaded = pipeline.planning.load(pipeline.projects.open("reform"))
    assert reloaded
    assert reloaded.shot_by_id("S001").approval_status is ApprovalStatus.APPROVED
    assert reloaded.shot_by_id("S002").approval_status is ApprovalStatus.REGENERATE


def test_decisions_comments_are_persisted_with_turkish_intact(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    path = context.layout.review_dir / "review_decisions.json"
    path.write_bytes(
        orjson.dumps({"S001": {"decision": "REJECTED", "comment": "Işık çok sert; değiştir."}})
    )
    pipeline.import_decisions(context, manifest, path)

    stored = {d.shot_id: d for d in pipeline.review.stored_decisions(context)}
    assert stored["S001"].comment == "Işık çok sert; değiştir."


def test_unknown_shot_in_decisions_is_rejected(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    path = context.layout.review_dir / "review_decisions.json"
    path.write_bytes(orjson.dumps({"S999": {"decision": "APPROVED", "comment": ""}}))
    with pytest.raises(ReviewError, match="unknown shots"):
        pipeline.import_decisions(context, manifest, path)


def test_invalid_decision_value_is_rejected(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    path = context.layout.review_dir / "review_decisions.json"
    path.write_bytes(orjson.dumps({"S001": {"decision": "MAYBE", "comment": ""}}))
    with pytest.raises(ReviewError, match="invalid"):
        pipeline.import_decisions(context, manifest, path)


def test_malformed_decisions_file_is_rejected(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    path = context.layout.review_dir / "review_decisions.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ReviewError, match="not valid JSON"):
        pipeline.import_decisions(context, manifest, path)


def test_missing_decisions_file_is_rejected(built, tmp_path: Path):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest
    with pytest.raises(ReviewError, match="not found"):
        pipeline.import_decisions(context, manifest, tmp_path / "nope.json")


def test_regenerate_decision_forces_a_new_asset(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    manifest = pipeline.planning.load(context)
    assert manifest

    target = next(s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.GENERATE)
    path = context.layout.review_dir / "review_decisions.json"
    path.write_bytes(orjson.dumps({target.id: {"decision": "REGENERATE", "comment": "tekrar"}}))
    pipeline.import_decisions(context, manifest, path)

    report = pipeline.build("reform")
    assert target.id in report.generation.generated


# -- exports ---------------------------------------------------------------------------------------


def test_csv_has_the_documented_columns_and_one_row_per_shot(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    text = (context.layout.root / report.export.csv_path).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))

    manifest = pipeline.planning.load(context)
    assert manifest
    assert len(rows) == len(manifest.shots)
    assert list(rows[0]) == list(CSV_COLUMNS)


def test_csv_preserves_turkish_and_marks_timing_as_estimated(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    text = (context.layout.root / report.export.csv_path).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))

    assert any("ç" in row["narration_text"] or "ş" in row["narration_text"] for row in rows)
    assert all(row["timing_is_estimated"] == "true" for row in rows)
    assert all(row["fps"] == "25" for row in rows)


def test_csv_has_a_bom_so_excel_reads_utf8(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    assert (context.layout.root / report.export.csv_path).read_bytes().startswith(b"\xef\xbb\xbf")


def test_csv_timecodes_are_continuous(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    text = (context.layout.root / report.export.csv_path).read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))

    assert rows[0]["start_timecode"] == "00:00:00:00"
    for previous, current in itertools.pairwise(rows):
        assert current["start_timecode"] == previous["end_timecode"]


def test_deferred_shots_have_no_asset_path_in_the_csv(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    text = (context.layout.root / report.export.csv_path).read_text(encoding="utf-8-sig")
    rows = {row["shot_id"]: row for row in csv.DictReader(io.StringIO(text))}

    manifest = pipeline.planning.load(context)
    assert manifest
    for shot in manifest.ordered_shots:
        if shot.source_strategy in {SourceStrategy.ARCHIVE_SEARCH, SourceStrategy.MAP_RENDER}:
            assert rows[shot.id]["asset_path"] == ""


def test_reuse_row_points_at_the_source_shots_asset(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    text = (context.layout.root / report.export.csv_path).read_text(encoding="utf-8-sig")
    rows = {row["shot_id"]: row for row in csv.DictReader(io.StringIO(text))}

    manifest = pipeline.planning.load(context)
    assert manifest
    reuse = next(s for s in manifest.ordered_shots if s.source_strategy is SourceStrategy.REUSE)
    assert rows[reuse.id]["asset_path"]
    assert rows[reuse.id]["asset_path"] == rows[reuse.reuse_of_shot_id]["asset_path"]


def test_manifest_json_is_portable_and_self_describing(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    payload = orjson.loads((context.layout.root / report.export.manifest_path).read_bytes())

    assert payload["timing_is_estimated"] is True
    assert payload["shot_count"] == len(payload["shots"])
    assert payload["script_hash"] and payload["channel_config_hash"]
    assert payload["character_registry_hash"]


def test_compiled_prompts_file_explains_every_skipped_shot(built):
    pipeline, _ = built
    context = pipeline.projects.open("reform")
    payload = orjson.loads((context.layout.prompts_dir / "compiled_prompts.json").read_bytes())

    for entry in payload["prompts"]:
        if entry["compiled"]:
            assert entry["canonical_prompt"]
            assert entry["prompt_hash"]
        else:
            assert entry["reason"]


# -- review page -----------------------------------------------------------------------------------


def test_review_page_is_self_contained_turkish_html(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    html = (context.layout.root / report.review_path).read_text(encoding="utf-8")

    assert html.startswith("<!doctype html>")
    assert 'lang="tr"' in html
    assert "Görsel Onay" in html
    assert "tahmini" in html
    # Self-contained: no external requests of any kind.
    assert "http://" not in html
    assert "<script" not in html
    assert "data:image/jpeg;base64," in html


def test_review_page_shows_prompts_constraints_and_statuses(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    html = (context.layout.root / report.review_path).read_text(encoding="utf-8")

    assert "Kanonik prompt" in html
    assert "Negatif kısıtlar" in html
    assert "Tarihsel kısıtlar" in html
    assert "Karakter referansları" in html
    assert "Martin Luther" in html


def test_edit_plan_lists_every_shot_with_timecodes(built):
    pipeline, report = built
    context = pipeline.projects.open("reform")
    html = (context.layout.root / report.export.edit_plan_path).read_text(encoding="utf-8")
    manifest = pipeline.planning.load(context)
    assert manifest

    assert "Kurgu Planı" in html
    assert "tahminidir" in html
    for shot in manifest.ordered_shots:
        assert shot.id in html


def test_status_report_reflects_the_build(built):
    pipeline, _ = built
    status = pipeline.status("reform")

    assert status.slug == "reform"
    assert status.status is WorkflowStatus.EXPORTED
    assert status.shot_count >= 8
    assert status.ready_assets == status.generatable_count
    assert status.qa_status is QAStatus.PASS
    assert status.last_error_code is None
