"""Application settings and configuration loading.

Two kinds of configuration exist and are deliberately kept apart:

* :class:`Settings` — *operational* configuration from the environment (credentials, model
  names, timeouts, ceilings). Never committed, never logged.
* :class:`~tarih_video_factory.domain.channel.ChannelConfig` and
  :class:`~tarih_video_factory.domain.character.CharacterRegistry` — *editorial* configuration
  from YAML files that live with the project and are hashed into every artifact.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Final, Literal

import orjson
import yaml
from pydantic import AliasChoices, Field, SecretStr
from pydantic import ValidationError as PydanticValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from tarih_video_factory.domain.base import DomainModel
from tarih_video_factory.domain.channel import ChannelConfig
from tarih_video_factory.domain.character import CharacterRegistry
from tarih_video_factory.exceptions import ConfigurationError

__all__ = [
    "DEFAULT_CHANNEL_RESOURCE",
    "DEFAULT_CHARACTERS_RESOURCE",
    "Settings",
    "canonical_hash",
    "get_settings",
    "load_channel_config",
    "load_character_registry",
    "packaged_default_path",
]

DEFAULT_CHANNEL_RESOURCE: Final = "channel.default.yaml"
DEFAULT_CHARACTERS_RESOURCE: Final = "characters.default.yaml"


class Settings(BaseSettings):
    """Operational settings, resolved from the process environment and an optional ``.env``.

    Mock mode requires none of these values.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        frozen=True,
        # Tests and the composition root construct Settings by field name; the environment
        # aliases below exist because OPENAI_* variables are vendor-defined and cannot carry
        # the TVF_ prefix.
        populate_by_name=True,
    )

    # --- OpenAI ---------------------------------------------------------------------------
    openai_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("OPENAI_API_KEY")
    )
    openai_base_url: str | None = Field(
        default=None, validation_alias=AliasChoices("OPENAI_BASE_URL")
    )
    openai_text_model: str = Field(
        default="gpt-5.1", validation_alias=AliasChoices("OPENAI_TEXT_MODEL")
    )
    openai_image_model: str = Field(
        default="gpt-image-2", validation_alias=AliasChoices("OPENAI_IMAGE_MODEL")
    )
    openai_max_retries: int = Field(
        default=3, ge=0, le=10, validation_alias=AliasChoices("OPENAI_MAX_RETRIES")
    )
    openai_timeout_seconds: float = Field(
        default=120.0, gt=0.0, validation_alias=AliasChoices("OPENAI_TIMEOUT_SECONDS")
    )
    openai_enable_image_generation: bool = Field(
        default=False,
        validation_alias=AliasChoices("OPENAI_ENABLE_IMAGE_GENERATION"),
        description="Independent hard gate for image spend, additional to --provider openai.",
    )

    # --- Application ----------------------------------------------------------------------
    projects_root: Path = Field(
        default=Path("projects"), validation_alias=AliasChoices("TVF_PROJECTS_ROOT")
    )
    examples_root: Path = Field(
        default=Path("examples"), validation_alias=AliasChoices("TVF_EXAMPLES_ROOT")
    )
    channel_config_path: Path | None = Field(
        default=None, validation_alias=AliasChoices("TVF_CHANNEL_CONFIG_PATH")
    )
    character_registry_path: Path | None = Field(
        default=None, validation_alias=AliasChoices("TVF_CHARACTER_REGISTRY_PATH")
    )
    log_format: Literal["text", "json"] = Field(
        default="text", validation_alias=AliasChoices("TVF_LOG_FORMAT")
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO", validation_alias=AliasChoices("TVF_LOG_LEVEL")
    )
    planner_max_attempts: int = Field(
        default=3, ge=1, le=6, validation_alias=AliasChoices("TVF_PLANNER_MAX_ATTEMPTS")
    )

    # --- Ceilings (a channel.yaml `budget` block overrides these per project) --------------
    max_images_per_run: int = Field(
        default=60, ge=0, validation_alias=AliasChoices("TVF_MAX_IMAGES_PER_RUN")
    )
    max_image_cost_usd: float = Field(
        default=10.0, ge=0.0, validation_alias=AliasChoices("TVF_MAX_IMAGE_COST_USD")
    )
    max_text_planning_cost_usd: float = Field(
        default=2.0, ge=0.0, validation_alias=AliasChoices("TVF_MAX_TEXT_PLANNING_COST_USD")
    )

    run_openai_tests: bool = Field(
        default=False, validation_alias=AliasChoices("TVF_RUN_OPENAI_TESTS")
    )

    @property
    def has_openai_credentials(self) -> bool:
        """Return whether an OpenAI API key is configured."""
        return self.openai_api_key is not None and bool(self.openai_api_key.get_secret_value())


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings singleton.

    Cached so that a single ``.env`` read serves the whole run. Tests construct ``Settings``
    directly instead of mutating this cache.
    """
    return Settings()


def canonical_hash(model: DomainModel) -> str:
    """Return a SHA-256 over the canonical JSON form of a configuration model.

    Hashing the validated model rather than the raw file text means comments, key ordering and
    whitespace do not change the hash, while any semantic change does.
    """
    payload = orjson.dumps(model.model_dump(mode="json"), option=orjson.OPT_SORT_KEYS)
    return hashlib.sha256(payload).hexdigest()


def packaged_default_path(resource_name: str) -> Path:
    """Return the filesystem path of a packaged default configuration resource."""
    return Path(str(resources.files("tarih_video_factory.resources").joinpath(resource_name)))


def _read_yaml_mapping(path: Path, *, what: str) -> dict[str, Any]:
    if not path.is_file():
        raise ConfigurationError(f"{what} not found: {path}")
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigurationError(f"{what} could not be read: {path} ({exc.strerror})") from exc
    except UnicodeDecodeError as exc:
        raise ConfigurationError(f"{what} is not valid UTF-8: {path}") from exc

    try:
        parsed = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"{what} is not valid YAML: {path}\n{exc}") from exc

    if parsed is None:
        parsed = {}
    if not isinstance(parsed, dict):
        raise ConfigurationError(f"{what} must contain a YAML mapping at the top level: {path}")
    return parsed


def load_channel_config(path: Path) -> ChannelConfig:
    """Load and validate a channel configuration YAML file."""
    data = _read_yaml_mapping(path, what="channel configuration")
    try:
        return ChannelConfig.model_validate(data)
    except PydanticValidationError as exc:
        raise ConfigurationError(f"invalid channel configuration: {path}\n{exc}") from exc


def load_character_registry(path: Path) -> CharacterRegistry:
    """Load and validate a character registry YAML file.

    The file may be a mapping with a ``characters`` key or a bare list of characters.
    """
    if not path.is_file():
        raise ConfigurationError(f"character registry not found: {path}")
    try:
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"character registry is not valid YAML: {path}\n{exc}") from exc
    except OSError as exc:
        raise ConfigurationError(f"character registry could not be read: {path}") from exc

    if parsed is None:
        parsed = {"characters": []}
    if isinstance(parsed, list):
        parsed = {"characters": parsed}
    if not isinstance(parsed, dict):
        raise ConfigurationError(f"character registry must be a mapping or a list: {path}")

    try:
        return CharacterRegistry.model_validate(parsed)
    except PydanticValidationError as exc:
        raise ConfigurationError(f"invalid character registry: {path}\n{exc}") from exc
