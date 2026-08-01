"""VisualQA port — SCAFFOLD ONLY. No adapter implements this in v0.1.

Technical QA (does the file open, is it 1920x1080, is it blank, is it a duplicate) is
implemented today by the Pillow adapter. *Semantic* QA — is this actually the right historical
figure, in period-correct clothing, without anachronisms or garbled text — needs a multimodal
model and is deliberately deferred rather than approximated.

Intended future behaviour:

* Receive the delivery image, the shot's narration text, the compiled prompt, the resolved
  character variants and their reference images.
* Return one :class:`VisualQAFinding` per checked dimension, each with a confidence value and a
  short user-facing explanation — never chain-of-thought.
* Findings are advisory: they set ``WARN`` and surface in the review page. Only a human, or a
  future explicitly-configured policy, may turn a semantic finding into a hard ``FAIL``.
"""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.character import CharacterReference
from tarih_video_factory.domain.enums import QASeverity
from tarih_video_factory.domain.shot import Shot
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["VisualQA", "VisualQADimension", "VisualQAFinding", "VisualQARequest"]


class VisualQADimension(StrEnum):
    """Semantic dimensions a future multimodal reviewer would assess."""

    CORRECT_HISTORICAL_CHARACTER = "CORRECT_HISTORICAL_CHARACTER"
    CHARACTER_REFERENCE_CONSISTENCY = "CHARACTER_REFERENCE_CONSISTENCY"
    PERIOD_CLOTHING = "PERIOD_CLOTHING"
    ANACHRONISTIC_OBJECTS = "ANACHRONISTIC_OBJECTS"
    UNWANTED_TEXT = "UNWANTED_TEXT"
    ANATOMICAL_ERRORS = "ANATOMICAL_ERRORS"
    SCENE_SCRIPT_RELEVANCE = "SCENE_SCRIPT_RELEVANCE"
    COMPOSITION_QUALITY = "COMPOSITION_QUALITY"


class VisualQARequest(DomainModel):
    """Input to a future multimodal reviewer."""

    shot: Shot
    delivery_image_path: Path
    reference_image_paths: list[Path] = Field(default_factory=list)
    characters: list[CharacterReference] = Field(default_factory=list)
    dimensions: list[VisualQADimension] = Field(default_factory=list)


class VisualQAFinding(DomainModel):
    """One assessed dimension."""

    dimension: VisualQADimension
    passed: bool
    severity: QASeverity = QASeverity.WARNING
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str = Field(description="Short and user-facing. Never chain-of-thought.")


@runtime_checkable
class VisualQA(Protocol):
    """Semantic review of a generated image. Not implemented in v0.1."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def review(self, request: VisualQARequest) -> list[VisualQAFinding]:
        """Assess an image against the requested dimensions."""
        ...
