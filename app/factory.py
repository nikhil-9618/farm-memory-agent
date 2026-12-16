"""Build the service from settings. Fails loudly on bad configuration."""

from __future__ import annotations

from typing import Any

from .config import Settings, load_settings
from .llm import GroqLLM
from .memory import MemoryStore
from .service import FarmService


def build_memory_store(settings: Settings) -> MemoryStore:
    from hindsight_client import Hindsight

    # max_attempts=1: MemoryStore owns retries with backoff, so attempts do not multiply.
    client = Hindsight(
        base_url=settings.hindsight_base_url,
        api_key=settings.hindsight_api_key or None,
        timeout=settings.memory_timeout,
        max_attempts=1,
    )
    return MemoryStore(client)


def build_llm(settings: Settings) -> GroqLLM:
    return GroqLLM(
        api_key=settings.groq_api_key or "missing",
        model=settings.groq_model,
        fallback_model=settings.groq_fallback_model,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout,
    )


def build_service(
    settings: Settings | None = None,
    *,
    memory: Any = None,
    llm: Any = None,
) -> FarmService:
    if memory is None or llm is None:
        settings = settings or load_settings(require_keys=True)
        memory = memory or build_memory_store(settings)
        llm = llm or build_llm(settings)
    return FarmService(memory=memory, llm=llm)
