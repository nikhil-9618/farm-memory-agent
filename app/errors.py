"""Application errors with a stable JSON error contract."""

from __future__ import annotations


class AppError(Exception):
    """Base error that the API returns as {error, message, retryable}."""

    code = "internal_error"
    status_code = 500
    retryable = False

    def __init__(self, message: str | None = None, *, retryable: bool | None = None):
        super().__init__(message or self.default_message())
        self.message = message or self.default_message()
        if retryable is not None:
            self.retryable = retryable

    @classmethod
    def default_message(cls) -> str:
        return "Unexpected error."

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "retryable": self.retryable}


class BadRequest(AppError):
    code = "invalid_request"
    status_code = 400

    @classmethod
    def default_message(cls) -> str:
        return "The request is not valid."


class Unauthorized(AppError):
    code = "unauthorized"
    status_code = 401

    @classmethod
    def default_message(cls) -> str:
        return "Authentication failed."


class FarmNotFound(AppError):
    code = "farm_not_found"
    status_code = 404

    @classmethod
    def default_message(cls) -> str:
        return "Farm not found."


class MemoryAuthError(AppError):
    code = "hindsight_auth_failed"
    status_code = 503

    @classmethod
    def default_message(cls) -> str:
        return "Memory backend rejected the API key. Check HINDSIGHT_API_KEY and HINDSIGHT_BASE_URL."


class MemoryUnavailable(AppError):
    code = "hindsight_unavailable"
    status_code = 503
    retryable = True

    @classmethod
    def default_message(cls) -> str:
        return "Memory backend is temporarily unavailable."


class MemoryNotConfigured(AppError):
    code = "hindsight_unavailable"
    status_code = 503

    @classmethod
    def default_message(cls) -> str:
        return "Memory backend is not configured."


class LLMUnavailable(AppError):
    code = "llm_unavailable"
    status_code = 503
    retryable = True

    @classmethod
    def default_message(cls) -> str:
        return "Advisor is temporarily unavailable. No memory was saved for this turn."


class SeedDisabled(AppError):
    code = "seed_disabled"
    status_code = 503

    @classmethod
    def default_message(cls) -> str:
        return "Seeding is disabled. Set ADMIN_SEED_TOKEN to enable it."
