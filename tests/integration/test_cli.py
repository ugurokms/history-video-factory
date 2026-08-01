"""CLI behaviour: exit codes, provider defaults and stage wiring."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import orjson
import pytest
from typer.testing import CliRunner

from tarih_video_factory.cli import app
from tarih_video_factory.config import get_settings
from tests.conftest import EXAMPLES_ROOT

pytestmark = pytest.mark.integration


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.fixture(autouse=True)
def isolated_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the CLI's cached settings at a throwaway workspace with no credentials."""
    monkeypatch.setenv("TVF_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.setenv("TVF_EXAMPLES_ROOT", str(EXAMPLES_ROOT))
    monkeypatch.setenv("TVF_LOG_LEVEL", "ERROR")
    for name in ("OPENAI_API_KEY", "OPENAI_ENABLE_IMAGE_GENERATION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)  # keep a developer's real .env out of the run
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def invoke(runner: CliRunner, *args: str):
    return runner.invoke(app, list(args), catch_exceptions=False)


def test_version(runner: CliRunner):
    result = invoke(runner, "version")
    assert result.exit_code == 0
    assert "tarih-video-factory" in result.stdout


def test_build_defaults_to_mock_and_needs_no_api_key(runner: CliRunner):
    assert "OPENAI_API_KEY" not in os.environ
    result = invoke(runner, "build", "reform")
    assert result.exit_code == 0, result.stdout
    assert "Hat tamamlandı" in result.stdout


def test_build_json_output_is_machine_readable(runner: CliRunner):
    result = invoke(runner, "build", "reform", "--json")
    assert result.exit_code == 0
    payload = orjson.loads(result.stdout)
    assert payload["qa_status"] == "PASS"
    assert payload["shots"] >= 8
    assert payload["csv"].endswith("shot_list.csv")


def test_individual_stages_run_in_order(runner: CliRunner, tmp_path: Path):
    script = EXAMPLES_ROOT / "reform" / "input" / "script.md"
    assert invoke(runner, "init", "asama").exit_code == 0
    assert invoke(runner, "ingest", "asama", "--script", str(script)).exit_code == 0
    assert invoke(runner, "plan", "asama").exit_code == 0
    assert invoke(runner, "compile-prompts", "asama").exit_code == 0
    assert invoke(runner, "generate", "asama").exit_code == 0
    assert invoke(runner, "qa", "asama").exit_code == 0
    assert invoke(runner, "review", "asama").exit_code == 0
    assert invoke(runner, "export", "asama").exit_code == 0

    status = invoke(runner, "status", "asama", "--json")
    assert status.exit_code == 0
    assert orjson.loads(status.stdout)["status"] == "EXPORTED"


def test_import_decisions_command(runner: CliRunner, tmp_path: Path):
    invoke(runner, "build", "reform")
    decisions = tmp_path / "projects" / "reform" / "review" / "review_decisions.json"
    payload = orjson.loads(decisions.read_bytes())
    payload["S001"] = {"decision": "APPROVED", "comment": "tamam"}
    decisions.write_bytes(orjson.dumps(payload))

    result = invoke(runner, "import-decisions", "reform", "--file", str(decisions))
    assert result.exit_code == 0
    assert "karar uygulandı" in result.stdout


def test_plan_before_ingest_fails_with_guidance(runner: CliRunner):
    invoke(runner, "init", "bos")
    result = invoke(runner, "plan", "bos")
    assert result.exit_code == 1
    assert "ingest" in result.output


def test_unknown_project_fails_with_guidance(runner: CliRunner):
    result = invoke(runner, "status", "yokproje")
    assert result.exit_code == 1


def test_invalid_slug_is_rejected(runner: CliRunner):
    result = invoke(runner, "init", "Büyük Harf")
    assert result.exit_code == 1


def test_duplicate_init_is_rejected(runner: CliRunner):
    assert invoke(runner, "init", "tekrar").exit_code == 0
    assert invoke(runner, "init", "tekrar").exit_code == 1


def test_openai_image_provider_is_refused_without_credentials(runner: CliRunner):
    invoke(runner, "build", "reform")
    result = invoke(runner, "generate", "reform", "--provider", "openai")
    assert result.exit_code == 1
    assert "OPENAI_API_KEY" in result.output


def test_openai_image_provider_is_refused_without_the_spend_gate(
    runner: CliRunner, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key-000000")
    monkeypatch.setenv("OPENAI_ENABLE_IMAGE_GENERATION", "false")
    get_settings.cache_clear()

    invoke(runner, "build", "reform")
    result = invoke(runner, "generate", "reform", "--provider", "openai")
    assert result.exit_code == 1
    assert "OPENAI_ENABLE_IMAGE_GENERATION" in result.output


def test_dry_run_makes_no_images(runner: CliRunner, tmp_path: Path):
    result = invoke(runner, "build", "reform", "--dry-run")
    assert result.exit_code == 0
    originals = tmp_path / "projects" / "reform" / "assets" / "originals"
    assert list(originals.iterdir()) == []
