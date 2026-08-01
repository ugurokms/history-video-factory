"""Deterministic placeholder image provider.

Produces a real, valid PNG for every shot so that the full pipeline — generation, technical QA,
review page, CSV export — runs offline at zero cost. The same compiled prompt always produces
byte-identical output, which is what makes the idempotency tests meaningful.
"""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

from tarih_video_factory.ports.image_provider import (
    ImageEditRequest,
    ImageGenerationRequest,
    ImageGenerationResult,
    ImageProviderCapabilities,
)
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["MockImageProvider"]

# The bundled default font has no Turkish-specific glyphs. Placeholder captions are
# transliterated so they stay readable; this affects the mock image ONLY and never touches
# narration text, prompts, exports or the review page.
_ASCII_FALLBACK = str.maketrans(
    {
        "ç": "c",
        "Ç": "C",
        "ğ": "g",
        "Ğ": "G",
        "ı": "i",
        "İ": "I",
        "ö": "o",
        "Ö": "O",
        "ş": "s",
        "Ş": "S",
        "ü": "u",
        "Ü": "U",
        "’": "'",
        "“": '"',
        "”": '"',
        "—": "-",
        "…": "...",
    }
)


class MockImageProvider:
    """Generates labelled placeholder PNGs."""

    def __init__(self) -> None:
        self._metadata = ProviderMetadata(
            name="mock",
            model="placeholder-v1",
            version="1",
            requires_credentials=False,
            is_billable=False,
        )

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        return self._metadata

    @property
    def capabilities(self) -> ImageProviderCapabilities:
        """Return what the mock provider supports."""
        return ImageProviderCapabilities(
            supports_reference_images=True,
            max_reference_images=8,
            supports_negative_prompt=True,
            supports_edit=False,
            supported_sizes=["1920x1080"],
            output_formats=["png"],
        )

    def health_check(self) -> ProviderHealth:
        """Always healthy — nothing external is contacted."""
        return ProviderHealth(healthy=True, detail="mock image provider needs no credentials")

    def generate(self, request: ImageGenerationRequest) -> ImageGenerationResult:
        """Render a deterministic placeholder for the request."""
        image = self._render(request)
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=False)
        return ImageGenerationResult(
            image_bytes=buffer.getvalue(),
            mime_type="image/png",
            width=request.width,
            height=request.height,
            request_id=f"mock-{request.prompt.prompt_hash[:12]}",
            cost_usd=None,
            cost_is_known=False,
        )

    def edit(self, request: ImageEditRequest) -> ImageGenerationResult:
        """Not supported by the mock provider."""
        raise NotImplementedError(
            f"MockImageProvider cannot edit images (requested for {request.shot_id})"
        )

    # -- rendering ---------------------------------------------------------------------------

    def _render(self, request: ImageGenerationRequest) -> Image.Image:
        digest = request.prompt.prompt_hash
        background = self._colour(digest, 0, base=28, spread=46)
        accent = self._colour(digest, 3, base=120, spread=110)

        image = Image.new("RGB", (request.width, request.height), background)
        draw = ImageDraw.Draw(image)

        margin = max(24, request.width // 24)
        draw.rectangle(
            (margin, margin, request.width - margin, request.height - margin),
            outline=accent,
            width=max(2, request.width // 480),
        )

        title_size = max(28, request.height // 14)
        body_size = max(16, request.height // 34)
        title_font = self._font(title_size)
        body_font = self._font(body_size)

        draw.text((margin * 2, margin * 2), _ascii(request.shot_id), font=title_font, fill=accent)

        lines = [
            f"{request.width}x{request.height} - {request.output_format.upper()}",
            f"prompt {digest[:16]}",
            "",
            *self._wrap(_ascii(request.prompt.canonical_prompt), width=64, limit=6),
            "",
            "MOCK PLACEHOLDER - not a generated artwork",
        ]
        y = margin * 2 + title_size + margin
        for line in lines:
            draw.text((margin * 2, y), line, font=body_font, fill=(226, 226, 226))
            y += int(body_size * 1.55)

        return image

    @staticmethod
    def _colour(digest: str, offset: int, *, base: int, spread: int) -> tuple[int, int, int]:
        values = [int(digest[(offset + i) * 2 : (offset + i) * 2 + 2], 16) for i in range(3)]
        return tuple(base + value * spread // 255 for value in values)  # type: ignore[return-value]

    @staticmethod
    def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
        try:
            return ImageFont.load_default(size=size)
        except (OSError, TypeError):  # pragma: no cover - very old Pillow builds
            return ImageFont.load_default()

    @staticmethod
    def _wrap(text: str, *, width: int, limit: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if len(candidate) > width:
                lines.append(current)
                current = word
                if len(lines) == limit:
                    break
            else:
                current = candidate
        if current and len(lines) < limit:
            lines.append(current)
        if len(lines) == limit:
            lines[-1] = lines[-1][: width - 3] + "..."
        return lines


def _ascii(text: str) -> str:
    """Transliterate Turkish characters for the bundled placeholder font."""
    return text.translate(_ASCII_FALLBACK)
