"""Explicit exception hierarchy.

Every failure surfaced to the CLI is a :class:`TarihVideoFactoryError` carrying a stable
``code`` (used in logs, job records and exit reporting) and a user-facing message. Provider
exceptions are re-raised as :class:`ProviderError` with a sanitised message so that credentials
can never reach a log line or an error report.
"""

from __future__ import annotations

__all__ = [
    "BudgetExceededError",
    "ConfigurationError",
    "ExportError",
    "GenerationError",
    "PlanningError",
    "ProjectNotFoundError",
    "PromptCompilationError",
    "ProviderError",
    "QAError",
    "ReviewError",
    "ScriptIngestError",
    "StateTransitionError",
    "StorageError",
    "TarihVideoFactoryError",
    "ValidationError",
]


class TarihVideoFactoryError(Exception):
    """Base class for every error raised by this application."""

    code = "TVF_ERROR"

    def __init__(self, message: str, *, details: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def __str__(self) -> str:
        return self.message


class ConfigurationError(TarihVideoFactoryError):
    """Invalid or missing configuration (channel YAML, character registry, settings)."""

    code = "TVF_CONFIGURATION"


class ValidationError(TarihVideoFactoryError):
    """Input or intermediate data failed validation."""

    code = "TVF_VALIDATION"


class ProjectNotFoundError(TarihVideoFactoryError):
    """The requested project slug does not exist on disk."""

    code = "TVF_PROJECT_NOT_FOUND"


class StateTransitionError(TarihVideoFactoryError):
    """An illegal workflow state transition was attempted."""

    code = "TVF_STATE_TRANSITION"


class ScriptIngestError(TarihVideoFactoryError):
    """The script could not be read, decoded or segmented."""

    code = "TVF_SCRIPT_INGEST"


class PlanningError(TarihVideoFactoryError):
    """Shot planning failed, or the planner returned output that could not be validated."""

    code = "TVF_PLANNING"


class PromptCompilationError(TarihVideoFactoryError):
    """A prompt could not be compiled from the shot and configuration."""

    code = "TVF_PROMPT_COMPILATION"


class GenerationError(TarihVideoFactoryError):
    """Asset generation failed for reasons inside this application's control."""

    code = "TVF_GENERATION"


class ProviderError(TarihVideoFactoryError):
    """An external provider call failed after all bounded retries were exhausted.

    The message is sanitised: it never contains API keys, headers or raw request bodies.
    """

    code = "TVF_PROVIDER"

    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model: str | None = None,
        retry_count: int = 0,
        details: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message, details=details)
        self.provider = provider
        self.model = model
        self.retry_count = retry_count


class BudgetExceededError(TarihVideoFactoryError):
    """A configured cost or volume ceiling would be exceeded by the next call."""

    code = "TVF_BUDGET_EXCEEDED"


class QAError(TarihVideoFactoryError):
    """QA could not be performed (as distinct from QA finding a problem)."""

    code = "TVF_QA"


class ReviewError(TarihVideoFactoryError):
    """Review page generation or decision import failed."""

    code = "TVF_REVIEW"


class StorageError(TarihVideoFactoryError):
    """A filesystem operation failed or would violate an immutability guarantee."""

    code = "TVF_STORAGE"


class ExportError(TarihVideoFactoryError):
    """Manifest, CSV or HTML export failed."""

    code = "TVF_EXPORT"
