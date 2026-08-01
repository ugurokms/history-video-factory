"""ImageProcessor port — technical inspection and delivery standardisation.

Kept separate from :mod:`tarih_video_factory.ports.visual_qa`: this port answers *technical*
questions (does the file decode, what are its dimensions, is it blank) and produces the
delivery derivative. Semantic historical review is a different concern with a different port.

It exists so that ``QAService`` and ``GenerationService`` never import Pillow directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.asset import AssetTransformation, DeliveryFitPolicy
from tarih_video_factory.domain.base import DomainModel

__all__ = ["ImageInspection", "ImageProcessor", "StandardizedImage"]


class ImageInspection(DomainModel):
    """Everything technical QA needs to know about one image file."""

    path: str
    exists: bool
    opened: bool
    error: str | None = None
    image_format: str | None = None
    mode: str | None = None
    width: int | None = Field(default=None, ge=0)
    height: int | None = Field(default=None, ge=0)
    bytes_size: int | None = Field(default=None, ge=0)
    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    mean_luminance: float | None = Field(
        default=None, ge=0.0, le=255.0, description="0 = pure black, 255 = pure white."
    )
    luminance_stddev: float | None = Field(
        default=None, ge=0.0, description="Near zero means a flat, featureless image."
    )

    @property
    def aspect_ratio(self) -> float | None:
        """Return width/height, or ``None`` when dimensions are unknown or degenerate."""
        if not self.width or not self.height:
            return None
        return self.width / self.height


class StandardizedImage(DomainModel):
    """A delivery-format derivative plus the record of how it was produced."""

    image_bytes: bytes
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    transformation: AssetTransformation


@runtime_checkable
class ImageProcessor(Protocol):
    """Inspects image files and produces delivery derivatives."""

    def inspect(self, path: Path) -> ImageInspection:
        """Inspect a file on disk. Never raises for a bad image — it reports the failure."""
        ...

    def standardize(
        self,
        image_bytes: bytes,
        *,
        target_width: int,
        target_height: int,
        policy: DeliveryFitPolicy,
    ) -> StandardizedImage:
        """Fit provider output to the delivery frame without uncontrolled stretching.

        Raises:
            QAError: when the input bytes cannot be decoded.
        """
        ...

    def thumbnail(self, path: Path, *, max_width: int) -> bytes | None:
        """Return small JPEG bytes for embedding in the review page.

        Returns ``None`` when the file is missing or cannot be decoded, so that review-page
        rendering never fails because of one bad asset.
        """
        ...
