"""Technical image QA: inspection, delivery standardisation and duplicate detection."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

import pytest
from PIL import Image

from tarih_video_factory.adapters.pillow_qa import PillowImageProcessor
from tarih_video_factory.domain.asset import DeliveryFitPolicy, TransformationKind
from tarih_video_factory.exceptions import QAError


@pytest.fixture
def processor() -> PillowImageProcessor:
    return PillowImageProcessor()


def write_image(path: Path, size: tuple[int, int], colour=(120, 90, 40), noise: bool = True):
    image = Image.new("RGB", size, colour)
    if noise:
        for x in range(0, size[0], 7):
            for y in range(0, size[1], 5):
                image.putpixel((x, y), ((x * 13) % 256, (y * 7) % 256, 200))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, format="PNG")
    return path


# -- inspection ---------------------------------------------------------------------------------


def test_missing_file_is_reported_not_raised(processor, tmp_path: Path):
    result = processor.inspect(tmp_path / "nope.png")
    assert result.exists is False
    assert result.opened is False
    assert result.error


def test_undecodable_file_is_reported_not_raised(processor, tmp_path: Path):
    path = tmp_path / "broken.png"
    path.write_bytes(b"this is not a png")
    result = processor.inspect(path)
    assert result.exists is True
    assert result.opened is False
    assert "could not decode" in (result.error or "")
    # The checksum is still available even for a corrupt file.
    assert result.checksum_sha256


def test_valid_image_reports_format_and_dimensions(processor, tmp_path: Path):
    path = write_image(tmp_path / "ok.png", (1920, 1080))
    result = processor.inspect(path)
    assert result.opened is True
    assert result.image_format == "PNG"
    assert (result.width, result.height) == (1920, 1080)
    assert result.aspect_ratio == pytest.approx(16 / 9, abs=1e-6)
    assert result.bytes_size and result.bytes_size > 0


def test_checksum_matches_the_file_bytes(processor, tmp_path: Path):
    path = write_image(tmp_path / "ok.png", (64, 36))
    expected = hashlib.sha256(path.read_bytes()).hexdigest()
    assert processor.inspect(path).checksum_sha256 == expected


def test_all_black_image_has_near_zero_luminance(processor, tmp_path: Path):
    path = write_image(tmp_path / "black.png", (64, 36), colour=(0, 0, 0), noise=False)
    result = processor.inspect(path)
    assert result.mean_luminance == pytest.approx(0.0, abs=0.001)


def test_flat_image_has_near_zero_variance(processor, tmp_path: Path):
    path = write_image(tmp_path / "flat.png", (64, 36), colour=(128, 128, 128), noise=False)
    result = processor.inspect(path)
    assert result.luminance_stddev == pytest.approx(0.0, abs=0.001)


def test_textured_image_has_variance(processor, tmp_path: Path):
    path = write_image(tmp_path / "busy.png", (128, 72))
    assert (processor.inspect(path).luminance_stddev or 0) > 1.5


def test_identical_files_share_a_checksum(processor, tmp_path: Path):
    a = write_image(tmp_path / "a.png", (64, 36), noise=False)
    b = tmp_path / "b.png"
    b.write_bytes(a.read_bytes())
    assert processor.inspect(a).checksum_sha256 == processor.inspect(b).checksum_sha256


def test_different_files_differ_in_checksum(processor, tmp_path: Path):
    a = write_image(tmp_path / "a.png", (64, 36), colour=(10, 10, 10), noise=False)
    b = write_image(tmp_path / "b.png", (64, 36), colour=(11, 10, 10), noise=False)
    assert processor.inspect(a).checksum_sha256 != processor.inspect(b).checksum_sha256


# -- standardisation ------------------------------------------------------------------------------


def encode(size: tuple[int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (30, 40, 50)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_matching_size_is_passed_through(processor):
    result = processor.standardize(
        encode((1920, 1080)),
        target_width=1920,
        target_height=1080,
        policy=DeliveryFitPolicy.CROP,
    )
    assert result.transformation.kind is TransformationKind.NONE
    assert (result.width, result.height) == (1920, 1080)


def test_same_ratio_is_scaled_without_cropping(processor):
    result = processor.standardize(
        encode((1280, 720)),
        target_width=1920,
        target_height=1080,
        policy=DeliveryFitPolicy.CROP,
    )
    assert result.transformation.kind is TransformationKind.RESIZE
    assert result.transformation.crop_box is None


def test_different_ratio_is_centre_cropped_under_the_crop_policy(processor):
    # 1536x1024 is 3:2, the closest landscape size the image model offers.
    result = processor.standardize(
        encode((1536, 1024)),
        target_width=1920,
        target_height=1080,
        policy=DeliveryFitPolicy.CROP,
    )
    assert result.transformation.kind is TransformationKind.CROP_TO_FIT
    assert (result.width, result.height) == (1920, 1080)
    left, upper, right, lower = result.transformation.crop_box
    assert right - left == 1536  # full width kept
    assert lower - upper == 864  # height cropped to 16:9
    assert upper == (1024 - 864) // 2  # centred


def test_letterbox_policy_pads_instead_of_cropping(processor):
    result = processor.standardize(
        encode((1024, 1024)),
        target_width=1920,
        target_height=1080,
        policy=DeliveryFitPolicy.LETTERBOX,
    )
    assert result.transformation.kind is TransformationKind.LETTERBOX
    assert result.transformation.crop_box is None
    assert result.transformation.letterbox_color


def test_standardized_output_is_a_valid_png_of_the_target_size(processor, tmp_path: Path):
    result = processor.standardize(
        encode((1536, 1024)),
        target_width=1920,
        target_height=1080,
        policy=DeliveryFitPolicy.CROP,
    )
    path = tmp_path / "out.png"
    path.write_bytes(result.image_bytes)
    inspection = processor.inspect(path)
    assert inspection.opened
    assert (inspection.width, inspection.height) == (1920, 1080)


def test_undecodable_bytes_raise_a_qa_error(processor):
    with pytest.raises(QAError, match="could not be decoded"):
        processor.standardize(
            b"not an image", target_width=1920, target_height=1080, policy=DeliveryFitPolicy.CROP
        )


def test_thumbnail_returns_none_for_a_missing_file(processor, tmp_path: Path):
    assert processor.thumbnail(tmp_path / "nope.png", max_width=320) is None


def test_thumbnail_downscales(processor, tmp_path: Path):
    path = write_image(tmp_path / "big.png", (1920, 1080))
    payload = processor.thumbnail(path, max_width=320)
    assert payload
    with Image.open(io.BytesIO(payload)) as image:
        assert image.width == 320
