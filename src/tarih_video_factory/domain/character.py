"""Character registry: canonical identity and period-correct appearance.

The registry is the single source of truth for what a historical figure looks like in a given
year. Prompt compilation reads it so that the same person stays recognisably the same person
across an entire documentary, wearing clothing appropriate to the scene date.
"""

from __future__ import annotations

import itertools

from pydantic import Field, model_validator

from tarih_video_factory.domain.base import DomainModel, RevalidatingModel
from tarih_video_factory.domain.enums import ApprovalStatus

__all__ = ["CharacterPeriodVariant", "CharacterReference", "CharacterRegistry"]

CHARACTER_ID_PATTERN = r"^[a-z][a-z0-9_]{1,63}$"


class CharacterPeriodVariant(DomainModel):
    """How a character should be depicted during a specific span of years."""

    id: str = Field(pattern=CHARACTER_ID_PATTERN)
    label: str
    valid_from_year: int
    valid_to_year: int
    clothing: str = Field(min_length=1, description="Period-correct clothing description.")
    age_guidance: str | None = None
    reference_path: str | None = Field(
        default=None,
        description="Project-relative path. Not required to exist in mock mode.",
    )
    notes: str | None = None

    @model_validator(mode="after")
    def _check_range(self) -> CharacterPeriodVariant:
        if self.valid_to_year < self.valid_from_year:
            raise ValueError(f"variant {self.id}: valid_to_year precedes valid_from_year")
        return self

    def covers_year(self, year: int) -> bool:
        """Return whether this variant applies to a scene set in ``year``."""
        return self.valid_from_year <= year <= self.valid_to_year


class CharacterReference(DomainModel):
    """Canonical identity of a historical figure plus its period variants."""

    id: str = Field(pattern=CHARACTER_ID_PATTERN)
    display_name: str = Field(min_length=1)
    primary_reference_path: str | None = None
    birth_year: int | None = None
    death_year: int | None = None
    facial_traits: list[str] = Field(default_factory=list)
    prohibited_traits: list[str] = Field(default_factory=list)
    historical_notes: str | None = None
    source_attribution: str | None = None
    approval_status: ApprovalStatus = ApprovalStatus.PENDING
    variants: list[CharacterPeriodVariant] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_variants(self) -> CharacterReference:
        if (
            self.birth_year is not None
            and self.death_year is not None
            and self.death_year < self.birth_year
        ):
            raise ValueError(f"{self.id}: death_year precedes birth_year")

        seen: set[str] = set()
        for variant in self.variants:
            if variant.id in seen:
                raise ValueError(f"{self.id}: duplicate variant id {variant.id}")
            seen.add(variant.id)
            if self.birth_year is not None and variant.valid_from_year < self.birth_year:
                raise ValueError(
                    f"{self.id}/{variant.id}: variant starts before the character was born"
                )
            if self.death_year is not None and variant.valid_to_year > self.death_year:
                raise ValueError(f"{self.id}/{variant.id}: variant extends beyond the lifetime")

        ordered = sorted(self.variants, key=lambda v: v.valid_from_year)
        for earlier, later in itertools.pairwise(ordered):
            if later.valid_from_year <= earlier.valid_to_year:
                raise ValueError(
                    f"{self.id}: variants {earlier.id} and {later.id} overlap "
                    f"({earlier.valid_from_year}-{earlier.valid_to_year} vs "
                    f"{later.valid_from_year}-{later.valid_to_year})"
                )
        return self

    def variant_for_year(self, year: int) -> CharacterPeriodVariant | None:
        """Return the variant covering ``year``, or ``None`` when no variant applies."""
        return next((v for v in self.variants if v.covers_year(year)), None)

    def age_in_year(self, year: int) -> int | None:
        """Return the character's age in ``year``, or ``None`` when the birth year is unknown."""
        if self.birth_year is None:
            return None
        return year - self.birth_year

    def is_alive_in_year(self, year: int) -> bool:
        """Return whether the character could plausibly appear in a scene set in ``year``."""
        if self.birth_year is not None and year < self.birth_year:
            return False
        return not (self.death_year is not None and year > self.death_year)

    @property
    def variant_ranges(self) -> str:
        """Return a human-readable summary of the covered year ranges, for error messages."""
        if not self.variants:
            return "(no variants defined)"
        return ", ".join(
            f"{v.id}:{v.valid_from_year}-{v.valid_to_year}"
            for v in sorted(self.variants, key=lambda v: v.valid_from_year)
        )


class CharacterRegistry(RevalidatingModel):
    """All characters available to a project."""

    characters: list[CharacterReference] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_unique(self) -> CharacterRegistry:
        seen: set[str] = set()
        for character in self.characters:
            if character.id in seen:
                raise ValueError(f"duplicate character id: {character.id}")
            seen.add(character.id)
        return self

    def get(self, character_id: str) -> CharacterReference | None:
        """Return the character with ``character_id``, or ``None``."""
        return next((c for c in self.characters if c.id == character_id), None)

    @property
    def ids(self) -> list[str]:
        """Return all known character ids."""
        return [c.id for c in self.characters]
