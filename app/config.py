"""Environment configuration. Fails loudly when required values are missing."""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

DEFAULT_HINDSIGHT_BASE_URL = "https://api.hindsight.ai"
DEFAULT_MODEL = "openai/gpt-oss-120b"
DEFAULT_FALLBACK_MODEL = "qwen/qwen3-32b"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


class ConfigError(RuntimeError):
    """Raised when the application configuration is invalid."""


@dataclass(frozen=True)
class Settings:
    hindsight_base_url: str
    hindsight_api_key: str
    groq_api_key: str
    groq_model: str = DEFAULT_MODEL
    groq_fallback_model: str = DEFAULT_FALLBACK_MODEL
    admin_seed_token: str = ""
    api_base_url: str = ""
    allow_local_memory: bool = False
    llm_temperature: float = 0.3
    llm_timeout: float = 30.0
    memory_timeout: float = 60.0


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _positive_float(name: str, default: float, *, upper: float | None = None) -> float:
    raw = _env(name)
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number. Got {raw!r}.") from exc
    if value <= 0 or (upper is not None and value > upper):
        limit = f"0 < value <= {upper}" if upper is not None else "value > 0"
        raise ConfigError(f"{name} is out of range ({limit}). Got {raw!r}.")
    return value


def load_settings(require_keys: bool = True) -> Settings:
    """Read settings from the environment.

    The memory backend URL must never point to localhost in deployed code.
    A local URL silently turns the Farm Memory Agent into a generic chatbot.
    """
    allow_local = _env("ALLOW_LOCAL_MEMORY") == "1"
    base_url = (_env("HINDSIGHT_BASE_URL") or DEFAULT_HINDSIGHT_BASE_URL).rstrip("/")
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ConfigError(
            f"HINDSIGHT_BASE_URL must be a full http(s) URL. Got {base_url!r}."
        )
    if parsed.hostname.lower() in LOCAL_HOSTS and not allow_local:
        raise ConfigError(
            "HINDSIGHT_BASE_URL points to a local address "
            f"({base_url}). Deployed code must use a public Hindsight URL. "
            "For local development only, set ALLOW_LOCAL_MEMORY=1."
        )
    if parsed.scheme == "http" and not allow_local and parsed.hostname.lower() not in LOCAL_HOSTS:
        raise ConfigError(
            f"HINDSIGHT_BASE_URL must use https. Got {base_url!r}."
        )

    hindsight_key = _env("HINDSIGHT_API_KEY")
    groq_key = _env("GROQ_API_KEY")
    missing = []
    if not hindsight_key:
        missing.append("HINDSIGHT_API_KEY")
    if not groq_key:
        missing.append("GROQ_API_KEY")
    if require_keys and missing:
        raise ConfigError(
            "Missing required environment variable(s): "
            + ", ".join(missing)
            + ". Set them in the environment or in the platform secrets."
        )

    temperature = _positive_float("LLM_TEMPERATURE", 0.3, upper=1.0)
    if not 0.2 <= temperature <= 0.4:
        temperature = 0.3

    api_base_url = _env("FMA_API_URL").rstrip("/")
    if api_base_url:
        api_parsed = urlparse(api_base_url)
        if api_parsed.scheme not in ("http", "https") or not api_parsed.hostname:
            raise ConfigError(f"FMA_API_URL must be a full http(s) URL. Got {api_base_url!r}.")

    return Settings(
        hindsight_base_url=base_url,
        hindsight_api_key=hindsight_key,
        groq_api_key=groq_key,
        groq_model=_env("GROQ_MODEL") or DEFAULT_MODEL,
        groq_fallback_model=_env("GROQ_FALLBACK_MODEL") or DEFAULT_FALLBACK_MODEL,
        admin_seed_token=_env("ADMIN_SEED_TOKEN"),
        api_base_url=api_base_url,
        allow_local_memory=allow_local,
        llm_temperature=temperature,
        llm_timeout=_positive_float("LLM_TIMEOUT", 30.0, upper=120.0),
        memory_timeout=_positive_float("HINDSIGHT_TIMEOUT", 60.0, upper=300.0),
    )
