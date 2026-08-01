"""VideoProvider port — SCAFFOLD ONLY. No adapter implements this in v0.1.

``motion_strategy=AI_VIDEO`` is recorded as planning intent; the editor animates stills for now.

Intended future behaviour:

* Text-to-video and image-to-video, the latter linked to the source still's asset id so that
  provenance survives.
* Asynchronous submission: ``submit`` returns a job handle, ``poll`` reports progress, and
  ``download`` fetches the finished file. Polling is bounded by a deadline, never unbounded.
* Bounded retries with the same budget guard as image generation.

A future xAI/Grok implementation must live entirely behind this port, and its request surface
must be written against the vendor's current official documentation — never from memory.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import Field

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.ports.provider import ProviderHealth, ProviderMetadata

__all__ = ["VideoJobHandle", "VideoJobState", "VideoProvider", "VideoRequest"]


class VideoJobState(StrEnum):
    """Lifecycle of an asynchronous video job."""

    SUBMITTED = "SUBMITTED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class VideoRequest(DomainModel):
    """One video generation call."""

    shot_id: str
    prompt: str = Field(min_length=1)
    source_image_path: str | None = Field(
        default=None, description="Set for image-to-video; None for text-to-video."
    )
    source_asset_id: str | None = None
    duration_seconds: float = Field(gt=0.0, le=20.0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: int = Field(default=25, gt=0)


class VideoJobHandle(DomainModel):
    """Server-side job identity and its last observed state."""

    provider_job_id: str
    state: VideoJobState
    progress_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    download_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None


@runtime_checkable
class VideoProvider(Protocol):
    """Generates video asynchronously. Not implemented in v0.1."""

    @property
    def metadata(self) -> ProviderMetadata:
        """Return the provider identity."""
        ...

    def health_check(self) -> ProviderHealth:
        """Return readiness without making a billable call."""
        ...

    def submit(self, request: VideoRequest) -> VideoJobHandle:
        """Submit a job and return its handle."""
        ...

    def poll(self, handle: VideoJobHandle) -> VideoJobHandle:
        """Return the current state of a submitted job."""
        ...

    def download(self, handle: VideoJobHandle) -> bytes:
        """Download the finished video bytes."""
        ...
