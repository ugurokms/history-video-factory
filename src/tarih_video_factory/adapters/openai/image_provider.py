"""OpenAI image provider.

Two independent gates protect against accidental spend: the caller must select
``--image-provider openai`` **and** ``OPENAI_ENABLE_IMAGE_GENERATION`` must be exactly ``true``.
Neither alone is sufficient, and no test exercises this adapter against the live API.

The model's supported sizes are not 16:9, so the provider returns its native size and the
generation service produces the 1920x1080 delivery derivative through the image processor,
recording the transformation. The original provider output is always preserved untouched.
"""

from __future__ import annotations

import base64
import binascii
from pathlib import Path
from typing import Any

from tarih_video_factory.adapters.openai.client import build_openai_client, call_with_retry
from tarih_video_factory.config import Settings
from tarih_video_factory.exceptions import ConfigurationError, ProviderError
from tarih_video_factory.logging import get_logger
from tarih_video_factory.ports.image_provider import (
    ImageEditRequest,
    ImageGenerationRequest,
    ImageGenerationResult,
    ImageProviderCapabilities,
)
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["OpenAIImageProvider"]

_log = get_logger(__name__)

# Sizes documented for the gpt-image family. None of them is 16:9, which is why the delivery
# derivative exists.
SUPPORTED_SIZES: tuple[str, ...] = ("1024x1024", "1536x1024", "1024x1536", "2048x2048")

#: Widest supported landscape size — the least destructive source for a 16:9 crop.
DEFAULT_SIZE = "1536x1024"

MAX_REFERENCE_IMAGES = 8


class OpenAIImageProvider:
    """Generates images with an OpenAI image model behind the ``ImageProvider`` port."""

    def __init__(
        self,
        settings: Settings,
        *,
        client: Any | None = None,
        size: str = DEFAULT_SIZE,
    ) -> None:
        if size not in SUPPORTED_SIZES:
            raise ConfigurationError(
                f"unsupported image size {size!r}; choose one of {', '.join(SUPPORTED_SIZES)}"
            )
        self._settings = settings
        self._client = client
        self._size = size
        self._metadata = ProviderMetadata(
            name="openai",
            model=settings.openai_image_model,
            version="1",
            requires_credentials=True,
            is_billable=True,
        )

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        return self._metadata

    @property
    def capabilities(self) -> ImageProviderCapabilities:
        """Return what this provider supports."""
        return ImageProviderCapabilities(
            supports_reference_images=True,
            max_reference_images=MAX_REFERENCE_IMAGES,
            # The image endpoint takes a single positive prompt; negative constraints are folded
            # into the prompt text by the compiler rather than sent as a separate field.
            supports_negative_prompt=False,
            supports_edit=True,
            supported_sizes=list(SUPPORTED_SIZES),
            output_formats=["png"],
        )

    def health_check(self) -> ProviderHealth:
        """Check configuration only. Never makes a billable call."""
        if not self._settings.has_openai_credentials:
            return ProviderHealth(healthy=False, detail="OPENAI_API_KEY is not set")
        if not self._settings.openai_enable_image_generation:
            return ProviderHealth(
                healthy=False,
                detail="OPENAI_ENABLE_IMAGE_GENERATION is not true; image generation is refused",
            )
        return ProviderHealth(
            healthy=True, detail=f"configured for {self._settings.openai_image_model}"
        )

    def generate(self, request: ImageGenerationRequest) -> ImageGenerationResult:
        """Generate one image, using reference images when the shot supplies them."""
        self._require_enabled()
        client = self._client or build_openai_client(self._settings)
        model = self._settings.openai_image_model
        references = [Path(path) for path in request.reference_image_paths[:MAX_REFERENCE_IMAGES]]

        for reference in references:
            if not reference.is_file():
                raise ProviderError(
                    f"reference image not found for {request.shot_id}: {reference}",
                    provider="openai",
                    model=model,
                )

        if references:
            response, retries = self._call_edit(client, request, references, model)
            operation = "images.edit"
        else:
            response, retries = call_with_retry(
                lambda: client.images.generate(
                    model=model,
                    prompt=request.prompt.provider_prompt,
                    size=self._size,
                    n=1,
                ),
                provider="openai",
                model=model,
                max_attempts=self._settings.openai_max_retries + 1,
                operation_name="images.generate",
            )
            operation = "images.generate"

        image_bytes = self._decode(response, shot_id=request.shot_id, model=model)
        usage = getattr(response, "usage", None)
        width, height = (int(part) for part in self._size.split("x"))

        _log.info(
            "provider.image.generated",
            provider="openai",
            model=model,
            operation=operation,
            shot_id=request.shot_id,
            retry_count=retries,
            bytes=len(image_bytes),
        )
        return ImageGenerationResult(
            image_bytes=image_bytes,
            mime_type="image/png",
            width=width,
            height=height,
            request_id=getattr(response, "id", None),
            revised_prompt=getattr(response.data[0], "revised_prompt", None),
            input_tokens=_optional_int(getattr(usage, "input_tokens", None)),
            output_tokens=_optional_int(getattr(usage, "output_tokens", None)),
            # The API does not return a billed amount. Recording an invented number would be
            # worse than recording that the cost is unknown.
            cost_usd=None,
            cost_is_known=False,
        )

    def edit(self, request: ImageEditRequest) -> ImageGenerationResult:
        """Edit an existing image. Not wired into the v0.1 pipeline."""
        raise NotImplementedError(
            "image editing is defined by the port but not yet used by any pipeline stage "
            f"(requested for {request.shot_id})"
        )

    # -- internals -----------------------------------------------------------------------------

    def _require_enabled(self) -> None:
        if not self._settings.openai_enable_image_generation:
            raise ConfigurationError(
                "OPENAI_ENABLE_IMAGE_GENERATION is not true. Real image generation is refused "
                "even when --image-provider openai is selected."
            )

    def _call_edit(
        self,
        client: Any,
        request: ImageGenerationRequest,
        references: list[Path],
        model: str,
    ) -> tuple[Any, int]:
        """Call the edit endpoint with reference images, closing every handle afterwards."""
        handles = [path.open("rb") for path in references]
        try:
            return call_with_retry(
                lambda: client.images.edit(
                    model=model,
                    image=handles,
                    prompt=request.prompt.provider_prompt,
                    size=self._size,
                    n=1,
                ),
                provider="openai",
                model=model,
                max_attempts=self._settings.openai_max_retries + 1,
                operation_name="images.edit",
            )
        finally:
            for handle in handles:
                handle.close()

    @staticmethod
    def _decode(response: Any, *, shot_id: str, model: str) -> bytes:
        data = getattr(response, "data", None)
        if not data:
            raise ProviderError(
                f"the image response for {shot_id} contained no data",
                provider="openai",
                model=model,
            )
        encoded = getattr(data[0], "b64_json", None)
        if not encoded:
            raise ProviderError(
                f"the image response for {shot_id} returned a URL rather than image bytes; "
                "this adapter requires base64 output",
                provider="openai",
                model=model,
            )
        try:
            return base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ProviderError(
                f"the image response for {shot_id} was not valid base64",
                provider="openai",
                model=model,
            ) from exc


def _optional_int(value: Any) -> int | None:
    """Coerce a usage field to ``int`` when present."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return None
