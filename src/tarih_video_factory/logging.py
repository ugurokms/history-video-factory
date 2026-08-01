"""Structured logging.

Console output is human-readable by default; the per-project ``logs/pipeline.jsonl`` file is
always newline-delimited JSON. Every event carries the bound run context (``project_id``,
``run_id``, ``stage`` and, where relevant, ``shot_id``).

A redaction processor removes any value whose key looks like a credential, so an API key can
never reach a log line even if it is accidentally bound to the context.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import structlog
from structlog.types import EventDict, Processor, WrappedLogger

__all__ = [
    "REDACTED",
    "bind_stage",
    "configure_logging",
    "get_logger",
    "redact_secrets",
    "run_context",
]

REDACTED = "***redacted***"

_SECRET_KEY_RE = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|authorization|credential|bearer)",
    re.IGNORECASE,
)
_SECRET_VALUE_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")


def redact_secrets(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
    """Remove credential-shaped keys and mask key-shaped values anywhere in the event."""
    for key in list(event_dict):
        if _SECRET_KEY_RE.search(str(key)):
            event_dict[key] = REDACTED
            continue
        value = event_dict[key]
        if isinstance(value, str) and _SECRET_VALUE_RE.search(value):
            event_dict[key] = _SECRET_VALUE_RE.sub(REDACTED, value)
    return event_dict


def _coerce_uuid(_logger: WrappedLogger, _method_name: str, event_dict: EventDict) -> EventDict:
    """Render UUID and Path values as strings so the JSON renderer never fails."""
    for key, value in event_dict.items():
        if isinstance(value, UUID | Path):
            event_dict[key] = str(value)
    return event_dict


_SHARED_PROCESSORS: list[Processor] = [
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    structlog.processors.StackInfoRenderer(),
    _coerce_uuid,
    redact_secrets,
]


def configure_logging(
    *,
    level: str = "INFO",
    console_format: Literal["text", "json"] = "text",
    log_file: Path | None = None,
) -> None:
    """Configure structlog and the stdlib root logger.

    Idempotent: calling it again replaces the handlers rather than stacking them.

    Args:
        level: Minimum level for both sinks.
        console_format: ``text`` for a readable console, ``json`` for machine-readable stderr.
        log_file: Optional JSONL file; parent directories are created.
    """
    structlog.configure(
        processors=[
            *_SHARED_PROCESSORS,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    console_renderer: Processor = (
        structlog.dev.ConsoleRenderer(colors=False)
        if console_format == "text"
        else structlog.processors.JSONRenderer(sort_keys=True)
    )

    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    stream_handler = logging.StreamHandler(stream=sys.stderr)
    stream_handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=_SHARED_PROCESSORS,
            processors=[
                structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                console_renderer,
            ],
        )
    )
    root.addHandler(stream_handler)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(
            structlog.stdlib.ProcessorFormatter(
                foreign_pre_chain=_SHARED_PROCESSORS,
                processors=[
                    structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.JSONRenderer(sort_keys=True),
                ],
            )
        )
        root.addHandler(file_handler)

    root.setLevel(level)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger for ``name``."""
    logger: structlog.stdlib.BoundLogger = structlog.get_logger(name)
    return logger


@contextmanager
def run_context(**values: Any) -> Iterator[None]:
    """Bind values (``project_id``, ``run_id``, …) to every event inside the block."""
    tokens = structlog.contextvars.bind_contextvars(**values)
    try:
        yield
    finally:
        structlog.contextvars.reset_contextvars(**tokens)


@contextmanager
def bind_stage(stage: str, **values: Any) -> Iterator[None]:
    """Bind a pipeline stage (and optional extras) to every event inside the block."""
    with run_context(stage=stage, **values):
        yield
