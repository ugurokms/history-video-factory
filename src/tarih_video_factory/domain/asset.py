"""Concrete asset files produced for a shot."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, utc_now
from tarih_video_factory.domain.enums import ApprovalStatus, AssetStatus, AssetType
from tarih_video_factory.domain.source import AssetSource

__all__ = ["Asset", "AssetTransformation", "DeliveryFitPolicy", "TransformationKind"]


class DeliveryFitPolicy(StrEnum):
    """How a provider image is fitted to the delivery frame when its size differs."""

    CROP = "CROP"
    LETTERBOX = "LETTERBOX"


class TransformationKind(StrEnum):
    """What was done to turn the provider original into the delivery copy."""

    NONE = "NONE"
    RESIZE = "RESIZE"
    CROP_TO_FIT = "CROP_TO_FIT"
    LETTERBOX = "LETTERBOX"


class AssetTransformation(DomainModel):
    """Record of how the delivery derivative was produced from the original."""

    kind: TransformationKind = TransformationKind.NONE
    source_width: int = Field(gt=0)
    source_height: int = Field(gt=0)
    target_width: int = Field(gt=0)
    target_height: int = Field(gt=0)
    crop_box: tuple[int, int, int, int] | None = Field(
        default=None, description="(left, upper, right, lower) in source pixels."
    )
    letterbox_color: str | None = None
    notes: str | None = None


class Asset(DomainModel):
    """A generated or acquired file bound to exactly one shot."""

    id: UUID = Field(default_factory=uuid4)
    project_id: UUID
    shot_id: str
    version: int = Field(ge=1)
    asset_type: AssetType
    status: AssetStatus = AssetStatus.PENDING
    approval_status: ApprovalStatus = ApprovalStatus.PENDING

    original_path: str | None = Field(default=None, description="Project-relative POSIX path.")
    delivery_path: str | None = None
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    bytes_size: int | None = Field(default=None, ge=0)
    mime_type: str | None = None
    checksum_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    provider: str
    model: str | None = None
    prompt_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    script_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    channel_config_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    character_registry_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    transformation: AssetTransformation | None = None
    source: AssetSource
    error_code: str | None = None
    error_message: str | None = Field(
        default=None, description="Sanitised — never contains credentials."
    )
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_ready_assets_are_complete(self) -> Asset:
        if self.status is AssetStatus.READY:
            missing = [
                name
                for name, value in (
                    ("original_path", self.original_path),
                    ("delivery_path", self.delivery_path),
                    ("checksum_sha256", self.checksum_sha256),
                    ("width", self.width),
                    ("height", self.height),
                )
                if value is None
            ]
            if missing:
                raise ValueError(
                    f"asset {self.shot_id} v{self.version}: READY requires {', '.join(missing)}"
                )
        return self

    @property
    def is_immutable(self) -> bool:
        """Return whether this asset must never be overwritten in place.

        Approved assets are frozen; regeneration must allocate a new version.
        """
        return self.approval_status is ApprovalStatus.APPROVED
