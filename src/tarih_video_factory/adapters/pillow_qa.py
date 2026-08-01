"""Pillow-backed image inspection and delivery standardisation."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image, ImageStat, UnidentifiedImageError

from tarih_video_factory.domain.asset import (
    AssetTransformation,
    DeliveryFitPolicy,
    TransformationKind,
)
from tarih_video_factory.exceptions import QAError
from tarih_video_factory.ports.image_processing import ImageInspection, StandardizedImage

__all__ = ["LETTERBOX_COLOR", "PillowImageProcessor"]

LETTERBOX_COLOR = "#000000"

# Guard against decompression-bomb inputs while still allowing large delivery masters.
Image.MAX_IMAGE_PIXELS = 64_000_000


class PillowImageProcessor:
    """Implements :class:`~tarih_video_factory.ports.image_processing.ImageProcessor`."""

    def inspect(self, path: Path) -> ImageInspection:
        """Inspect a file, reporting failures as data rather than raising."""
        if not path.is_file():
            return ImageInspection(
                path=path.as_posix(), exists=False, opened=False, error="file does not exist"
            )
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return ImageInspection(
                path=path.as_posix(), exists=True, opened=False, error=f"unreadable: {exc}"
            )

        checksum = hashlib.sha256(raw).hexdigest()
        try:
            with Image.open(io.BytesIO(raw)) as image:
                image.load()
                grey = image.convert("L")
                stats = ImageStat.Stat(grey)
                return ImageInspection(
                    path=path.as_posix(),
                    exists=True,
                    opened=True,
                    image_format=image.format,
                    mode=image.mode,
                    width=image.width,
                    height=image.height,
                    bytes_size=len(raw),
                    checksum_sha256=checksum,
                    mean_luminance=float(stats.mean[0]),
                    luminance_stddev=float(stats.stddev[0]),
                )
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            return ImageInspection(
                path=path.as_posix(),
                exists=True,
                opened=False,
                bytes_size=len(raw),
                checksum_sha256=checksum,
                error=f"could not decode image: {exc}",
            )

    def thumbnail(self, path: Path, *, max_width: int) -> bytes | None:
        """Return small JPEG bytes for the review page, or ``None`` when unavailable.

        The review page embeds these as data URIs so that it stays self-contained when opened
        from ``file://``; a full-resolution embed would make the page unusably large.
        """
        if not path.is_file():
            return None
        try:
            with Image.open(path) as opened:
                image = opened.convert("RGB")
                if image.width > max_width:
                    height = max(1, round(image.height * max_width / image.width))
                    image = image.resize((max_width, height), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="JPEG", quality=78, optimize=True)
                return buffer.getvalue()
        except (UnidentifiedImageError, OSError, ValueError):
            return None

    def standardize(
        self,
        image_bytes: bytes,
        *,
        target_width: int,
        target_height: int,
        policy: DeliveryFitPolicy,
    ) -> StandardizedImage:
        """Fit provider output to the delivery frame, recording exactly what was done."""
        try:
            with Image.open(io.BytesIO(image_bytes)) as opened:
                source = opened.convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise QAError(f"provider output could not be decoded: {exc}") from exc

        source_width, source_height = source.width, source.height

        if (source_width, source_height) == (target_width, target_height):
            return StandardizedImage(
                image_bytes=_encode(source),
                width=target_width,
                height=target_height,
                transformation=AssetTransformation(
                    kind=TransformationKind.NONE,
                    source_width=source_width,
                    source_height=source_height,
                    target_width=target_width,
                    target_height=target_height,
                    notes="provider output already matched the delivery frame",
                ),
            )

        source_ratio = source_width / source_height
        target_ratio = target_width / target_height

        if abs(source_ratio - target_ratio) < 1e-6:
            resized = source.resize((target_width, target_height), Image.Resampling.LANCZOS)
            return StandardizedImage(
                image_bytes=_encode(resized),
                width=target_width,
                height=target_height,
                transformation=AssetTransformation(
                    kind=TransformationKind.RESIZE,
                    source_width=source_width,
                    source_height=source_height,
                    target_width=target_width,
                    target_height=target_height,
                    notes="aspect ratio matched; scaled without cropping",
                ),
            )

        if policy is DeliveryFitPolicy.CROP:
            return self._crop_to_fit(source, target_width, target_height)
        return self._letterbox(source, target_width, target_height)

    @staticmethod
    def _crop_to_fit(
        source: Image.Image, target_width: int, target_height: int
    ) -> StandardizedImage:
        """Centre-crop to the delivery aspect ratio, then scale. Never stretches."""
        source_width, source_height = source.width, source.height
        target_ratio = target_width / target_height

        if source_width / source_height > target_ratio:
            crop_width = round(source_height * target_ratio)
            crop_height = source_height
        else:
            crop_width = source_width
            crop_height = round(source_width / target_ratio)

        left = (source_width - crop_width) // 2
        upper = (source_height - crop_height) // 2
        box = (left, upper, left + crop_width, upper + crop_height)
        result = source.crop(box).resize((target_width, target_height), Image.Resampling.LANCZOS)
        return StandardizedImage(
            image_bytes=_encode(result),
            width=target_width,
            height=target_height,
            transformation=AssetTransformation(
                kind=TransformationKind.CROP_TO_FIT,
                source_width=source_width,
                source_height=source_height,
                target_width=target_width,
                target_height=target_height,
                crop_box=box,
                notes="centre crop to the delivery aspect ratio, then scaled",
            ),
        )

    @staticmethod
    def _letterbox(source: Image.Image, target_width: int, target_height: int) -> StandardizedImage:
        """Scale to fit inside the frame and pad the remainder. Never stretches, never crops."""
        source_width, source_height = source.width, source.height
        scale = min(target_width / source_width, target_height / source_height)
        scaled_width = max(1, round(source_width * scale))
        scaled_height = max(1, round(source_height * scale))
        scaled = source.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)

        canvas = Image.new("RGB", (target_width, target_height), LETTERBOX_COLOR)
        canvas.paste(
            scaled, ((target_width - scaled_width) // 2, (target_height - scaled_height) // 2)
        )
        return StandardizedImage(
            image_bytes=_encode(canvas),
            width=target_width,
            height=target_height,
            transformation=AssetTransformation(
                kind=TransformationKind.LETTERBOX,
                source_width=source_width,
                source_height=source_height,
                target_width=target_width,
                target_height=target_height,
                letterbox_color=LETTERBOX_COLOR,
                notes="scaled to fit and padded; no cropping and no stretching",
            ),
        )


def _encode(image: Image.Image) -> bytes:
    """Encode as sRGB PNG."""
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=False)
    return buffer.getvalue()
