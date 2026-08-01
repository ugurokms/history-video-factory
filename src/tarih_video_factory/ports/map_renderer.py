"""MapRenderer port — SCAFFOLD ONLY. No adapter implements this in v0.1.

**A generative image model is never the authoritative source for historical borders, routes,
labels or geography.** ``SourceStrategy.MAP_RENDER`` shots are therefore never routed to an
image provider; the generation service refuses them and reports them as deferred.

Intended future behaviour:

* Deterministic rendering: GeoJSON geometry plus an explicit projection, rendered to SVG and
  then rasterised. The same input must always produce byte-identical output.
* Borders, routes, settlements and labels are declared as data, sourced from a citable
  historical atlas, and carried with an attribution.
* Channel visual styling (palette, texture, typography) is applied to the deterministic render.
* An AI-generated texture or parchment background may be composited **underneath** as a purely
  decorative layer. It may never carry geographic information.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["MapFeature", "MapFeatureKind", "MapRenderRequest", "MapRenderer"]


class MapFeatureKind(StrEnum):
    """Kinds of geographic feature a historical map may declare."""

    TERRITORY = "TERRITORY"
    BORDER = "BORDER"
    ROUTE = "ROUTE"
    SETTLEMENT = "SETTLEMENT"
    BATTLE = "BATTLE"
    LABEL = "LABEL"


class MapFeature(DomainModel):
    """One explicitly declared feature. Geometry is data, never inferred by a model."""

    kind: MapFeatureKind
    label: str | None = None
    label_language: str = "tr"
    geometry: dict[str, Any] = Field(description="GeoJSON geometry object.")
    style_tag: str | None = None
    source_citation: str | None = Field(
        default=None, description="Historical atlas or dataset backing this geometry."
    )


class MapRenderRequest(DomainModel):
    """A deterministic map render."""

    shot_id: str
    title: str | None = None
    year: int
    projection: str = Field(default="EPSG:3857")
    bounds: tuple[float, float, float, float] = Field(
        description="(min_lon, min_lat, max_lon, max_lat)."
    )
    features: list[MapFeature] = Field(default_factory=list)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    decorative_texture_path: str | None = Field(
        default=None,
        description="Optional AI-generated background. Decorative only; carries no geography.",
    )


@runtime_checkable
class MapRenderer(Protocol):
    """Renders historical maps deterministically. Not implemented in v0.1."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the renderer identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness."""
        ...

    def render(self, request: MapRenderRequest) -> bytes:
        """Render the map. The same request must always produce identical bytes."""
        ...
