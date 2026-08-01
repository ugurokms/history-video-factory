"""Secrets must never reach a log line."""

from __future__ import annotations

from tarih_video_factory.adapters.openai.client import sanitize_provider_error
from tarih_video_factory.logging import REDACTED, redact_secrets


def redact(**event) -> dict:
    return redact_secrets(None, "info", event)  # type: ignore[arg-type]  # processor signature


def test_credential_shaped_keys_are_removed():
    result = redact(
        api_key="sk-abcdef1234567890",
        openai_api_key="sk-zzzz",
        token="t",
        secret="s",
        password="p",
        authorization="Bearer x",
    )
    assert all(value == REDACTED for value in result.values())


def test_ordinary_keys_survive():
    result = redact(shot_id="S001", provider="openai", duration_ms=12)
    assert result == {"shot_id": "S001", "provider": "openai", "duration_ms": 12}


def test_key_shaped_values_are_masked_even_under_an_innocent_key():
    result = redact(event="call failed for sk-abcdef1234567890 while retrying")
    assert "sk-abcdef1234567890" not in result["event"]
    assert REDACTED in result["event"]


def test_case_insensitive_key_matching():
    assert redact(API_KEY="x")["API_KEY"] == REDACTED
    assert redact(Authorization="x")["Authorization"] == REDACTED


def test_provider_errors_are_sanitised():
    message = sanitize_provider_error(RuntimeError("bad key sk-abcdef1234567890 rejected"))
    assert "sk-abcdef1234567890" not in message
    assert "RuntimeError" in message


def test_authorization_headers_are_sanitised():
    message = sanitize_provider_error(RuntimeError("Authorization: Bearer abc123def456"))
    assert "abc123def456" not in message


def test_long_provider_errors_are_truncated():
    message = sanitize_provider_error(RuntimeError("x" * 5000))
    assert len(message) <= 420
