"""Shared test fixtures.

Everything runs offline against the mock providers. No test may make a paid API call.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tarih_video_factory.application.container import Container
from tarih_video_factory.application.pipeline import Pipeline
from tarih_video_factory.config import Settings
from tarih_video_factory.ports.clock import FixedClock

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_ROOT = REPO_ROOT / "examples"
REFORM_SCRIPT = EXAMPLES_ROOT / "reform" / "input" / "script.md"
REFORM_CHANNEL = EXAMPLES_ROOT / "reform" / "config" / "channel.yaml"
REFORM_CHARACTERS = EXAMPLES_ROOT / "reform" / "config" / "characters.yaml"


@pytest.fixture
def fixed_clock() -> FixedClock:
    """A deterministic clock, so timestamps never make an assertion flaky."""
    return FixedClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC), step=timedelta(seconds=1))


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings pointing at a throwaway projects root, with no credentials configured.

    ``_env_file=None`` keeps a developer's real ``.env`` out of the test run.
    """
    return Settings(
        _env_file=None,  # type: ignore[call-arg]  # pydantic-settings runtime option
        projects_root=tmp_path / "projects",
        examples_root=EXAMPLES_ROOT,
        openai_api_key=None,
        openai_enable_image_generation=False,
        log_level="WARNING",
    )


@pytest.fixture
def container(settings: Settings, fixed_clock: FixedClock) -> Container:
    """A container wired entirely with mock and local adapters."""
    return Container(settings, clock=fixed_clock)


@pytest.fixture
def pipeline(container: Container) -> Pipeline:
    """A pipeline over the throwaway workspace."""
    return Pipeline(container)


@pytest.fixture
def turkish_script(tmp_path: Path) -> Path:
    """A small Turkish script exercising every character that ingestion must preserve."""
    path = tmp_path / "script.md"
    path.write_text(
        "# Başlık\n\n"
        "Çağın ışığı: ığdır, İstanbul, çiçek, şehir, öğüt, üzüm.\n\n"
        "İkinci paragraf: ÇĞİÖŞÜ harfleri de korunmalıdır.\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def reform_script() -> Path:
    """The bundled Reform fixture script."""
    return REFORM_SCRIPT


@pytest.fixture(autouse=True)
def _quiet_logging() -> Iterator[None]:
    """Keep pipeline logging out of the pytest report."""
    from tarih_video_factory.logging import configure_logging

    configure_logging(level="CRITICAL", console_format="text")
    yield
