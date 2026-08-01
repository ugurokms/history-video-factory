"""OpenAI client construction, bounded retries and error sanitisation.

This is the only module that imports the OpenAI SDK, and it does so lazily so that mock mode
never requires the package to be importable or a key to be present.

Retries are ours, not the SDK's: the client is constructed with ``max_retries=0`` and
:func:`call_with_retry` applies a bounded, observable ``tenacity`` policy. Double retry layers
would multiply the real attempt count and the real spend.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from tarih_video_factory.config import Settings
from tarih_video_factory.exceptions import ConfigurationError, ProviderError
from tarih_video_factory.logging import get_logger

if TYPE_CHECKING:  # pragma: no cover - typing only
    from openai import OpenAI

__all__ = ["build_openai_client", "call_with_retry", "sanitize_provider_error"]

_log = get_logger(__name__)

_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b")
_MAX_ERROR_CHARS = 400


def build_openai_client(settings: Settings) -> OpenAI:
    """Construct an OpenAI client from settings.

    Raises:
        ConfigurationError: when the SDK is not installed or no API key is configured.
    """
    try:
        from openai import OpenAI  # lazy: mock mode must not need the SDK
    except ImportError as exc:  # pragma: no cover - depends on the install extra
        raise ConfigurationError(
            "the 'openai' package is not installed. Install it with "
            "`uv sync --all-extras` or use --provider mock."
        ) from exc

    if not settings.has_openai_credentials:
        raise ConfigurationError(
            "OPENAI_API_KEY is not set. Set it in .env, or use --provider mock."
        )

    assert settings.openai_api_key is not None  # noqa: S101  # guarded above
    return OpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        base_url=settings.openai_base_url,
        timeout=settings.openai_timeout_seconds,
        max_retries=0,
    )


def sanitize_provider_error(exc: BaseException) -> str:
    """Return a short error description that cannot contain a credential."""
    text = f"{type(exc).__name__}: {exc}"
    text = _KEY_RE.sub("***redacted***", text)
    # Consume the rest of the line: a bearer token is two tokens, not one.
    text = re.sub(r"(?i)(authorization|api[_-]?key)\s*[:=][^\n]*", r"\1=***redacted***", text)
    if len(text) > _MAX_ERROR_CHARS:
        text = text[:_MAX_ERROR_CHARS] + "…"
    return text


def _is_transient(exc: BaseException) -> bool:
    """Return whether an exception is worth retrying.

    Transient: timeouts, connection failures, rate limits and 5xx responses. A 4xx other than
    429 means the request itself is wrong; retrying it only wastes time and money.
    """
    try:
        import openai  # lazy: only reachable once the SDK is in use
    except ImportError:  # pragma: no cover - unreachable when a call has been made
        return False

    if isinstance(exc, openai.APITimeoutError | openai.APIConnectionError | openai.RateLimitError):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code >= 500
    return False


def call_with_retry[T](
    operation: Callable[[], T],
    *,
    provider: str,
    model: str | None,
    max_attempts: int,
    operation_name: str,
) -> tuple[T, int]:
    """Run ``operation`` with a bounded exponential-backoff retry policy.

    Returns:
        The operation result and the number of retries that were needed (0 on first success).

    Raises:
        ProviderError: when every attempt failed, with a sanitised message.
    """
    attempts = max(1, max_attempts)

    def _log_retry(state: RetryCallState) -> None:
        error = state.outcome.exception() if state.outcome is not None else None
        detail = sanitize_provider_error(error) if error is not None else ""
        _log.warning(
            "provider.retry",
            provider=provider,
            model=model,
            operation=operation_name,
            attempt=state.attempt_number,
            max_attempts=attempts,
            error=detail,
        )

    retryer = Retrying(
        stop=stop_after_attempt(attempts),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        retry=retry_if_exception(_is_transient),
        before_sleep=_log_retry,
        reraise=True,
    )
    try:
        result: T = retryer(operation)
    except Exception as exc:
        raise ProviderError(
            f"{operation_name} failed: {sanitize_provider_error(exc)}",
            provider=provider,
            model=model,
            retry_count=max(0, retryer.statistics.get("attempt_number", 1) - 1),
        ) from exc
    return result, max(0, retryer.statistics.get("attempt_number", 1) - 1)
