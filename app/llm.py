"""Groq LLM client with retries, a fallback model, and no memory writes."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from groq import APIConnectionError, APIStatusError, APITimeoutError, InternalServerError, RateLimitError

from .errors import LLMUnavailable

logger = logging.getLogger(__name__)


def _status_code(exc: Exception) -> int | None:
    value = getattr(exc, "status_code", None)
    return value if isinstance(value, int) else None


def _is_transient(exc: Exception) -> bool:
    if isinstance(exc, (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError, TimeoutError)):
        return True
    status = _status_code(exc)
    if status is not None:
        return status == 429 or status >= 500
    return False


def _model_missing(exc: Exception) -> bool:
    status = _status_code(exc)
    text = str(exc).lower()
    if status == 404 and "model" in text:
        return True
    if status == 400 and "model" in text and any(
        part in text for part in ("does not exist", "decommissioned", "not found", "not supported", "invalid model")
    ):
        return True
    return False


class GroqLLM:
    """Calls Groq chat completions. Falls back to a secondary model when needed."""

    def __init__(
        self,
        api_key: str,
        model: str,
        fallback_model: str = "",
        *,
        temperature: float = 0.3,
        timeout: float = 30.0,
        max_tokens: int = 700,
        attempts: int = 3,
        backoff: float = 0.8,
        sleep: Callable[[float], None] = time.sleep,
        client: Any = None,
    ):
        self.model = model
        self.fallback_model = fallback_model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.attempts = max(1, attempts)
        self.backoff = backoff
        self._sleep = sleep
        if client is not None:
            self.client = client
        else:
            from groq import Groq

            self.client = Groq(api_key=api_key, timeout=timeout, max_retries=0)

    def _models(self) -> list[str]:
        models = [self.model]
        if self.fallback_model and self.fallback_model != self.model:
            models.append(self.fallback_model)
        return models

    def chat(self, messages: list[dict[str, str]]) -> str:
        last: Exception | None = None
        for model in self._models():
            for attempt in range(self.attempts):
                try:
                    response = self.client.chat.completions.create(
                        model=model,
                        messages=messages,
                        temperature=self.temperature,
                        max_tokens=self.max_tokens,
                    )
                    text = (response.choices[0].message.content or "").strip()
                    if not text:
                        raise ValueError("Empty completion from Groq")
                    if model != self.model:
                        logger.warning("Primary model %s unavailable; answered with fallback %s", self.model, model)
                    return text
                except Exception as exc:  # noqa: BLE001 - classified below
                    last = exc
                    if _model_missing(exc):
                        logger.warning("Groq model %s is not available: %s", model, exc)
                        break  # try the next model
                    if not _is_transient(exc) or attempt == self.attempts - 1:
                        logger.error("Groq call failed with %s: %s", model, exc)
                        raise LLMUnavailable() from exc
                    delay = self.backoff * (2 ** attempt)
                    logger.warning("Groq transient error (attempt %d): %s; retry in %.1fs", attempt + 1, exc, delay)
                    self._sleep(delay)
        logger.error("All Groq models failed: %s", last)
        raise LLMUnavailable() from last
