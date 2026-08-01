"""Local storage: layout, atomic writes and asset version allocation."""

from __future__ import annotations

from pathlib import Path

import pytest

from tarih_video_factory.adapters.local_storage import LocalStorage
from tarih_video_factory.exceptions import StorageError
from tarih_video_factory.ports.storage import PROJECT_SUBDIRECTORIES


@pytest.fixture
def storage(tmp_path: Path) -> LocalStorage:
    return LocalStorage(tmp_path / "projects")


def test_create_project_builds_the_whole_tree(storage: LocalStorage):
    layout = storage.create_project("demo")
    for relative in PROJECT_SUBDIRECTORIES:
        assert (layout.root / relative).is_dir(), relative


def test_create_project_is_idempotent(storage: LocalStorage):
    storage.create_project("demo")
    storage.write_text(storage.layout("demo").input_dir / "keep.txt", "veri")
    storage.create_project("demo")
    assert (storage.layout("demo").input_dir / "keep.txt").read_text(encoding="utf-8") == "veri"


def test_project_exists_reflects_the_filesystem(storage: LocalStorage):
    assert not storage.project_exists("demo")
    storage.create_project("demo")
    assert storage.project_exists("demo")


def test_write_text_round_trips_turkish(storage: LocalStorage):
    storage.create_project("demo")
    path = storage.layout("demo").input_dir / "tr.txt"
    storage.write_text(path, "çğıİöşü")
    assert path.read_text(encoding="utf-8") == "çğıİöşü"


def test_write_is_atomic_and_leaves_no_temporary_files(storage: LocalStorage):
    storage.create_project("demo")
    directory = storage.layout("demo").input_dir
    storage.write_bytes(directory / "a.bin", b"\x00\x01")
    leftovers = [p.name for p in directory.iterdir() if p.name != "a.bin"]
    assert leftovers == []


def test_write_replaces_existing_content(storage: LocalStorage):
    storage.create_project("demo")
    path = storage.layout("demo").input_dir / "a.txt"
    storage.write_text(path, "eski")
    storage.write_text(path, "yeni")
    assert path.read_text(encoding="utf-8") == "yeni"


def test_read_missing_file_raises_storage_error(storage: LocalStorage):
    with pytest.raises(StorageError, match="could not read"):
        storage.read_bytes(Path("nope") / "missing.bin")


# -- versioning -------------------------------------------------------------------------------


def test_first_version_is_one(storage: LocalStorage):
    storage.create_project("demo")
    assert storage.next_asset_version("demo", "S001") == 1


def test_versions_increment_from_files_on_disk(storage: LocalStorage):
    storage.create_project("demo")
    storage.write_bytes(storage.original_asset_path("demo", "S001", 1, "mock"), b"x")
    assert storage.next_asset_version("demo", "S001") == 2

    storage.write_bytes(storage.original_asset_path("demo", "S001", 2, "mock"), b"x")
    assert storage.next_asset_version("demo", "S001") == 3


def test_versions_are_tracked_per_shot(storage: LocalStorage):
    storage.create_project("demo")
    storage.write_bytes(storage.original_asset_path("demo", "S001", 3, "mock"), b"x")
    assert storage.next_asset_version("demo", "S001") == 4
    assert storage.next_asset_version("demo", "S002") == 1


def test_a_delivery_file_alone_still_reserves_the_version(storage: LocalStorage):
    """An interrupted run may have written only one half of the pair."""
    storage.create_project("demo")
    storage.write_bytes(storage.delivery_asset_path("demo", "S001", 1, 1920, 1080), b"x")
    assert storage.next_asset_version("demo", "S001") == 2


def test_filenames_follow_the_documented_convention(storage: LocalStorage):
    assert (
        storage.original_asset_path("demo", "S001", 1, "openai").name
        == "S001_v001_openai_original.png"
    )
    assert (
        storage.delivery_asset_path("demo", "S001", 1, 1920, 1080).name
        == "S001_v001_delivery_1920x1080.png"
    )


def test_versions_are_zero_padded_to_three_digits(storage: LocalStorage):
    assert "v012" in storage.original_asset_path("demo", "S002", 12, "mock").name


def test_relative_returns_posix_paths(storage: LocalStorage):
    storage.create_project("demo")
    path = storage.delivery_asset_path("demo", "S001", 1, 1920, 1080)
    relative = storage.relative("demo", path)
    assert relative == "assets/delivery/S001_v001_delivery_1920x1080.png"
    assert "\\" not in relative


def test_resolve_is_the_inverse_of_relative(storage: LocalStorage):
    storage.create_project("demo")
    path = storage.delivery_asset_path("demo", "S001", 1, 1920, 1080)
    assert storage.resolve("demo", storage.relative("demo", path)) == path
