"""Shared provider metadata types used by every provider port."""

from __future__ import annotations

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel

__all__ = ["ProviderHealth", "ProviderMetadata"]


class ProviderMetadata(DomainModel):
    """Identity of a concrete provider implementation."""

    name: str = Field(description="Stable provider id, e.g. 'mock' or 'openai'.")
    model: str | None = None
    version: str = "1"
    requires_credentials: bool = False
    is_billable: bool = False


class ProviderHealth(DomainModel):
    """Result of a provider readiness check.

    A health check must never make a billable call.
    """

    healthy: bool
    detail: str = ""
