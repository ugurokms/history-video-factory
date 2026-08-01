"""ArchiveProvider port — SCAFFOLD ONLY. No adapter implements this in v0.1.

Shots planned as ``SourceStrategy.ARCHIVE_SEARCH`` stay ``MANUAL_REPLACEMENT_REQUIRED``: nothing
is searched, downloaded or licensed automatically yet.

Intended future behaviour:

* Search **public institutional sources only** — Wikimedia Commons, the Metropolitan Museum of
  Art, the Library of Congress, Europeana, the Rijksmuseum — through their documented APIs.
  Arbitrary web scraping is out of scope, permanently.
* Retain, for every candidate: source URL, institution, creator, date, native resolution,
  licence status, licence evidence (the URL or citation that supports the claim) and a local
  SHA-256 checksum of the downloaded bytes.
* ``LicenseStatus.UNKNOWN`` blocks automatic approval. It is never upgraded by inference; only a
  human, having seen the evidence, may change it.
* Rate limits and attribution requirements are the adapter's responsibility.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.enums import LicenseStatus
from tarih_video_factory.domain.source import AssetSource
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["ArchiveCandidate", "ArchiveProvider", "ArchiveSearchRequest"]


class ArchiveSearchRequest(DomainModel):
    """A search against one institutional collection."""

    shot_id: str
    query: str = Field(min_length=1)
    year_start: int | None = None
    year_end: int | None = None
    region: str | None = None
    min_width: int = Field(default=1920, gt=0)
    max_results: int = Field(default=10, ge=1, le=100)
    acceptable_licenses: list[LicenseStatus] = Field(
        default_factory=lambda: [LicenseStatus.PUBLIC_DOMAIN, LicenseStatus.CC0]
    )


class ArchiveCandidate(DomainModel):
    """One result, with everything needed to make a licensing decision."""

    title: str
    description: str | None = None
    thumbnail_url: str | None = None
    download_url: str
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    source: AssetSource
    relevance_note: str = Field(default="", description="Short and user-facing.")

    @property
    def may_auto_approve(self) -> bool:
        """Return whether this candidate can be used without explicit human sign-off."""
        return self.source.may_auto_approve


@runtime_checkable
class ArchiveProvider(Protocol):
    """Searches a public institutional collection. Not implemented in v0.1."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def search(self, request: ArchiveSearchRequest) -> list[ArchiveCandidate]:
        """Return licence-annotated candidates, best match first."""
        ...

    def download(self, candidate: ArchiveCandidate) -> bytes:
        """Download the full-resolution bytes for a candidate."""
        ...
