"""Channel configuration model.

Channel rules are data, never code. Application services read them from here; they must not
hardcode style, composition or historical rules. See ``docs/channel_configuration.md``.
"""

from __future__ import annotations

import re

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, RevalidatingModel

__all__ = [
    "BudgetConfig",
    "ChannelConfig",
    "ChannelIdentity",
    "CompositionConfig",
    "GenerationConfig",
    "HistoricalRulesConfig",
    "PaletteConfig",
    "PlanningConfig",
    "VideoConfig",
    "VisualStyleConfig",
]

_ASPECT_RE = re.compile(r"^(\d+):(\d+)$")


class ChannelIdentity(DomainModel):
    """Who the channel is."""

    name: str = Field(min_length=1)
    language: str = "tr"
    content_type: str = "historical_documentary"
    target_platform: str = "youtube"


class VideoConfig(DomainModel):
    """Delivery format and narration pacing."""

    aspect_ratio: str = Field(default="16:9", pattern=r"^\d+:\d+$")
    delivery_width: int = Field(default=1920, gt=0)
    delivery_height: int = Field(default=1080, gt=0)
    default_fps: int = Field(default=25, gt=0, le=120)
    estimated_words_per_minute: int = Field(default=135, gt=0, le=400)

    @model_validator(mode="after")
    def _check_aspect(self) -> VideoConfig:
        match = _ASPECT_RE.match(self.aspect_ratio)
        if match is None:  # pragma: no cover - guarded by the field pattern
            raise ValueError("aspect_ratio must look like '16:9'")
        num, den = int(match.group(1)), int(match.group(2))
        if den == 0:
            raise ValueError("aspect_ratio denominator must be non-zero")
        declared = num / den
        actual = self.delivery_width / self.delivery_height
        if abs(declared - actual) > 0.01:
            raise ValueError(
                f"aspect_ratio {self.aspect_ratio} disagrees with "
                f"{self.delivery_width}x{self.delivery_height}"
            )
        return self

    @property
    def aspect_ratio_value(self) -> float:
        """Return the aspect ratio as a float."""
        return self.delivery_width / self.delivery_height


class PaletteConfig(DomainModel):
    """Colour direction for the channel."""

    shadows: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)


class VisualStyleConfig(DomainModel):
    """House visual style, including the prohibitions compiled into negative constraints."""

    description: str = ""
    palette: PaletteConfig = Field(default_factory=PaletteConfig)
    contrast: str = "high"
    texture: str | None = None
    max_primary_focal_elements: int = Field(default=3, ge=1, le=8)
    mobile_readability: bool = True
    modern_objects_allowed: bool = False
    modern_flags_allowed: bool = False
    modern_borders_allowed: bool = False
    watermark_allowed: bool = False
    collage_allowed: bool = False
    accidental_text_allowed: bool = False


class CompositionConfig(DomainModel):
    """Framing rules applied to every shot."""

    edge_safe_margin_percent: int = Field(default=8, ge=0, le=25)
    face_readability_priority: bool = True
    clear_silhouettes: bool = True
    avoid_crowded_compositions: bool = True


class HistoricalRulesConfig(DomainModel):
    """Editorial rules that protect historical integrity."""

    use_period_appropriate_clothing: bool = True
    preserve_character_age_by_date: bool = True
    preserve_character_identity: bool = True
    do_not_invent_document_text: bool = True
    maps_require_deterministic_rendering: bool = True


class GenerationConfig(DomainModel):
    """How prompts are written and what the provider should return."""

    prompt_language: str = Field(default="en", description="'en' recommended for model quality.")
    preserve_turkish_proper_nouns: bool = True
    ordinary_scene_images_contain_no_text: bool = True
    output_format: str = Field(default="png", pattern=r"^(png|jpeg|webp)$")


class PlanningConfig(DomainModel):
    """Planner tuning. Cadence is guidance, not a uniform-duration requirement."""

    min_shot_seconds: float = Field(default=3.0, gt=0.0)
    target_shot_seconds: float = Field(default=6.0, gt=0.0)
    max_shot_seconds: float = Field(default=9.0, gt=0.0)
    max_shots: int = Field(default=200, ge=1)
    allow_ai_video: bool = True
    allow_reuse_with_crop: bool = True
    allow_archive_search: bool = True
    allow_map_render: bool = True

    @model_validator(mode="after")
    def _check_window(self) -> PlanningConfig:
        if not self.min_shot_seconds <= self.target_shot_seconds <= self.max_shot_seconds:
            raise ValueError("shot seconds must satisfy min <= target <= max")
        return self


class BudgetConfig(DomainModel):
    """Ceilings checked before any provider call is made."""

    max_images_per_run: int = Field(default=60, ge=0)
    max_image_cost_usd: float = Field(default=10.0, ge=0.0)
    max_text_planning_cost_usd: float = Field(default=2.0, ge=0.0)
    max_retries: int = Field(default=3, ge=0, le=10)


class ChannelConfig(RevalidatingModel):
    """The complete channel profile loaded from ``channel.yaml``."""

    channel: ChannelIdentity
    video: VideoConfig = Field(default_factory=VideoConfig)
    visual_style: VisualStyleConfig = Field(default_factory=VisualStyleConfig)
    composition: CompositionConfig = Field(default_factory=CompositionConfig)
    historical_rules: HistoricalRulesConfig = Field(default_factory=HistoricalRulesConfig)
    generation: GenerationConfig = Field(default_factory=GenerationConfig)
    planning: PlanningConfig = Field(default_factory=PlanningConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)

    @property
    def style_tags(self) -> list[str]:
        """Return stable identifiers for the style rules applied to a shot."""
        tags = [f"contrast:{self.visual_style.contrast}"]
        if self.visual_style.texture:
            tags.append(f"texture:{self.visual_style.texture}")
        if self.visual_style.mobile_readability:
            tags.append("mobile_readable")
        if not self.visual_style.modern_objects_allowed:
            tags.append("no_modern_objects")
        if self.composition.face_readability_priority:
            tags.append("face_readability")
        return tags
