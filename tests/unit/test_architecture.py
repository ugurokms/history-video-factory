"""Architectural constraints, checked mechanically rather than by convention.

The dependency rule is the thing that keeps future providers (archive, map, video) from
leaking into core logic, so it is worth a test rather than a comment.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "tarih_video_factory"

#: The composition root is the one module allowed to name concrete adapters.
COMPOSITION_ROOT = SRC / "application" / "container.py"


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
    return modules


def python_files(*relatives: str) -> list[Path]:
    files: list[Path] = []
    for relative in relatives:
        files.extend(sorted((SRC / relative).rglob("*.py")))
    return files


@pytest.mark.parametrize("path", python_files("domain"), ids=lambda p: p.name)
def test_domain_imports_nothing_from_the_rest_of_the_application(path: Path):
    forbidden = ("application", "ports", "adapters", "db", "exporters", "cli")
    for module in imported_modules(path):
        if not module.startswith("tarih_video_factory."):
            continue
        tail = module.removeprefix("tarih_video_factory.")
        assert not tail.startswith(forbidden), f"{path.name} imports {module}"


@pytest.mark.parametrize("path", python_files("domain"), ids=lambda p: p.name)
def test_domain_performs_no_io(path: Path):
    for module in imported_modules(path):
        assert module not in {"sqlalchemy", "jinja2", "openai", "PIL", "yaml", "requests"}, (
            f"{path.name} imports the I/O library {module}"
        )


@pytest.mark.parametrize("path", python_files("ports"), ids=lambda p: p.name)
def test_ports_depend_only_on_the_domain(path: Path):
    for module in imported_modules(path):
        if not module.startswith("tarih_video_factory."):
            continue
        tail = module.removeprefix("tarih_video_factory.")
        assert not tail.startswith(("adapters", "application", "db")), (
            f"{path.name} imports {module}"
        )


@pytest.mark.parametrize("path", python_files("application"), ids=lambda p: p.name)
def test_only_the_composition_root_imports_adapters(path: Path):
    if path == COMPOSITION_ROOT:
        return
    for module in imported_modules(path):
        assert not module.startswith("tarih_video_factory.adapters"), (
            f"{path.name} imports {module}; depend on a port and let the container inject it"
        )


@pytest.mark.parametrize("path", python_files("exporters"), ids=lambda p: p.name)
def test_exporters_do_not_import_adapters(path: Path):
    for module in imported_modules(path):
        assert not module.startswith("tarih_video_factory.adapters"), (
            f"{path.name} imports {module}"
        )


def test_only_the_openai_client_module_imports_the_openai_sdk():
    allowed = SRC / "adapters" / "openai" / "client.py"
    for path in sorted(SRC.rglob("*.py")):
        if path == allowed:
            continue
        modules = imported_modules(path)
        assert "openai" not in modules, f"{path} imports the OpenAI SDK directly"


def test_the_openai_sdk_is_imported_lazily():
    """Importing the adapter package must not require the SDK or a credential."""
    source = (SRC / "adapters" / "openai" / "client.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == "openai" for a in node.names):
            # A module-level import would have col_offset 0.
            assert node.col_offset > 0, "the OpenAI SDK must be imported inside a function"


def test_no_grab_bag_modules_exist():
    banned = {"utils.py", "helpers.py", "manager.py", "misc.py", "common.py"}
    offenders = [p.name for p in SRC.rglob("*.py") if p.name in banned]
    assert offenders == []


def test_cli_contains_no_business_logic():
    """The CLI may talk to the pipeline and to Typer, but not to services or repositories."""
    modules = imported_modules(SRC / "cli.py")
    for module in modules:
        assert not module.startswith("tarih_video_factory.db"), module
        assert not module.startswith("tarih_video_factory.adapters"), module
        assert not module.startswith("tarih_video_factory.application.services"), module
