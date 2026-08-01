"""ImageProvider port.

Implementations receive an already-compiled prompt. They must not re-write it, add channel
style, or decide historical constraints — that work belongs to the prompt compiler, so that the
same canonical prompt can be sent to any provider and cached by hash.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.shot import CompiledPrompt
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = [
    "ImageEditRequest",
    "ImageGenerationRequest",
    "ImageGenerationResult",
    "ImageProvider",
    "ImageProviderCapabilities",
]


class ImageProviderCapabilities(DomainModel):
    """What a concrete image provider can do."""

    supports_reference_images: bool = False
    max_reference_images: int = Field(default=0, ge=0)
    supports_negative_prompt: bool = Field(
        default=False,
        description="When False, negative constraints are folded into the positive prompt text.",
    )
    supports_edit: bool = False
    supported_sizes: list[str] = Field(
        default_factory=list, description="e.g. ['1024x1024', '1536x1024']."
    )
    output_formats: list[str] = Field(default_factory=lambda: ["png"])


class ImageGenerationRequest(DomainModel):
    """One image generation call."""

    shot_id: str
    prompt: CompiledPrompt
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    reference_image_paths: list[str] = Field(default_factory=list)
    output_format: str = "png"
    seed: int | None = None


class ImageEditRequest(DomainModel):
    """Reserved for a future edit/inpaint capability. No adapter implements this in v0.1."""

    shot_id: str
    prompt: CompiledPrompt
    base_image_path: str
    mask_path: str | None = None
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ImageGenerationResult(DomainModel):
    """Raw provider output plus operational metadata.

    The provider returns *bytes*. Deciding where they are stored, how they are versioned and
    how the delivery derivative is produced is the generation service's job, not the provider's.
    """

    image_bytes: bytes
    mime_type: str = "image/png"
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    request_id: str | None = None
    revised_prompt: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = Field(
        default=None,
        description="None when the provider does not report a reliable cost. Never invented.",
    )
    cost_is_known: bool = False


@runtime_checkable
class ImageProvider(Protocol):
    """Produces image bytes from a compiled prompt."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    @property
    def capabilities(self) -> ImageProviderCapabilities:
        """Return what this provider supports."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def generate(self, request: ImageGenerationRequest) -> ImageGenerationResult:
        """Generate one image.

        Raises:
            ProviderError: when the call fails after all bounded retries.
        """
        ...

    def edit(self, request: ImageEditRequest) -> ImageGenerationResult:
        """Edit an existing image.

        Raises:
            NotImplementedError: when :attr:`ImageProviderCapabilities.supports_edit` is False.
        """
        ...
