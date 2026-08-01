"""Prompt templates.

Prompt wording lives in Markdown/Jinja files, never in Python string literals, so that it can
be reviewed and versioned independently of the code that assembles it.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from jinja2 import Environment, PackageLoader, StrictUndefined, TemplateNotFound

from tarih_video_factory.exceptions import ConfigurationError

__all__ = ["PROMPT_TEMPLATES", "render_prompt_template"]

PROMPT_TEMPLATES = (
    "shot_planner_system.md",
    "shot_planner_user.md",
    "image_prompt_system.md",
)


@lru_cache(maxsize=1)
def _environment() -> Environment:
    return Environment(
        loader=PackageLoader("tarih_video_factory", "prompts"),
        undefined=StrictUndefined,
        autoescape=False,  # noqa: S701  # prompts are plain text, not HTML
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=False,
    )


def render_prompt_template(name: str, /, **context: Any) -> str:
    """Render a prompt template with a strict undefined policy.

    A missing variable is an error rather than a silently empty prompt section.

    Raises:
        ConfigurationError: when the template does not exist.
    """
    try:
        template = _environment().get_template(name)
    except TemplateNotFound as exc:
        raise ConfigurationError(f"prompt template not found: {name}") from exc
    return template.render(**context).strip()
