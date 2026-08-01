"""Composition root.

The single place where concrete adapters are chosen and wired to services. Everything else in
``application`` depends on ports only, which is what keeps the layering enforceable.

Providers default to ``mock`` everywhere. Selecting a real provider requires an explicit choice
*and* valid configuration; image generation additionally requires
``OPENAI_ENABLE_IMAGE_GENERATION=true``.
"""

from __future__ import annotations

from enum import StrEnum

from tarih_video_factory.adapters.local_storage import LocalStorage
from tarih_video_factory.adapters.mock.image_provider import MockImageProvider
from tarih_video_factory.adapters.mock.text_planner import MockTextPlanner
from tarih_video_factory.adapters.openai.image_provider import OpenAIImageProvider
from tarih_video_factory.adapters.openai.text_planner import OpenAITextPlanner
from tarih_video_factory.adapters.pillow_qa import PillowImageProcessor
from tarih_video_factory.adapters.static_review import StaticReviewRenderer
from tarih_video_factory.config import Settings
from tarih_video_factory.exceptions import ConfigurationError
from tarih_video_factory.ports.clock import Clock, SystemClock
from tarih_video_factory.ports.image_processing import ImageProcessor
from tarih_video_factory.ports.image_provider import ImageProvider
from tarih_video_factory.ports.review_renderer import ReviewRenderer
from tarih_video_factory.ports.storage import Storage
from tarih_video_factory.ports.text_planner import TextPlanner

__all__ = ["Container", "ProviderChoice"]


class ProviderChoice(StrEnum):
    """Provider selection exposed on the command line."""

    MOCK = "mock"
    OPENAI = "openai"


class Container:
    """Builds adapters for a run."""

    def __init__(
        self,
        settings: Settings,
        *,
        storage: Storage | None = None,
        image_processor: ImageProcessor | None = None,
        review_renderer: ReviewRenderer | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.storage: Storage = storage or LocalStorage(settings.projects_root)
        self.image_processor: ImageProcessor = image_processor or PillowImageProcessor()
        self.review_renderer: ReviewRenderer = review_renderer or StaticReviewRenderer()
        self.clock: Clock = clock or SystemClock()

    def text_planner(self, choice: ProviderChoice) -> TextPlanner:
        """Return the selected planner.

        Raises:
            ConfigurationError: when a real provider is selected without credentials.
        """
        if choice is ProviderChoice.MOCK:
            return MockTextPlanner()
        if not self.settings.has_openai_credentials:
            raise ConfigurationError(
                "--text-provider openai needs OPENAI_API_KEY. Set it in .env, or use "
                "--text-provider mock."
            )
        return OpenAITextPlanner(self.settings)

    def image_provider(self, choice: ProviderChoice) -> ImageProvider:
        """Return the selected image provider.

        Raises:
            ConfigurationError: when a real provider is selected without credentials, or with
                image generation still switched off.
        """
        if choice is ProviderChoice.MOCK:
            return MockImageProvider()
        if not self.settings.has_openai_credentials:
            raise ConfigurationError(
                "--image-provider openai needs OPENAI_API_KEY. Set it in .env, or use "
                "--image-provider mock."
            )
        if not self.settings.openai_enable_image_generation:
            raise ConfigurationError(
                "--image-provider openai also needs OPENAI_ENABLE_IMAGE_GENERATION=true. "
                "This second gate exists so that image spend is never accidental."
            )
        return OpenAIImageProvider(self.settings)
