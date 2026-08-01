"""Provenance and licensing of an asset.

Applies to AI-generated material (provider, model, prompt hash) and, once the archive adapters
land, to institutional archival material (URL, institution, creator, licence and evidence).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import LicenseStatus, license_permits_auto_approval

__all__ = ["AssetOrigin", "AssetSource"]


class AssetOrigin(StrEnum):
    """Where an asset came from."""

    AI_GENERATED = "AI_GENERATED"
    ARCHIVE = "ARCHIVE"
    MAP_RENDER = "MAP_RENDER"
    MANUAL_UPLOAD = "MANUAL_UPLOAD"
    DERIVED = "DERIVED"


class AssetSource(DomainModel):
    """Where an asset came from and whether it may legally be used."""

    origin: AssetOrigin
    provider: str | None = Field(default=None, description="e.g. 'mock', 'openai', 'wikimedia'.")
    model: str | None = None
    request_id: str | None = None
    source_url: str | None = None
    institution: str | None = None
    creator: str | None = None
    original_date: str | None = Field(
        default=None, description="Free-form historical date as published by the institution."
    )
    license_status: LicenseStatus = LicenseStatus.UNKNOWN
    license_evidence: str | None = Field(
        default=None, description="URL or citation supporting the licence claim."
    )
    attribution_text: str | None = None
    retrieved_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_licensing(self) -> AssetSource:
        if self.origin is AssetOrigin.ARCHIVE and not self.source_url:
            raise ValueError("archival sources require source_url")
        if self.license_status is LicenseStatus.CC_BY and not self.attribution_text:
            raise ValueError("CC_BY sources require attribution_text")
        return self

    @property
    def may_auto_approve(self) -> bool:
        """Return whether this source can clear review without explicit human sign-off.

        ``LicenseStatus.UNKNOWN`` is never treated as approved.
        """
        if self.origin is AssetOrigin.AI_GENERATED:
            return True
        return license_permits_auto_approval(self.license_status)
