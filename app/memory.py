"""Hindsight memory adapter: one bank per farm, retain / recall / reflect."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

from .errors import AppError, MemoryAuthError, MemoryUnavailable, FarmNotFound

logger = logging.getLogger(__name__)

FARM_PREFIX = "farm-"
META_PREFIX = "FARM_META: "
MISSION = (
    "Remember everything important about this farm across seasons: "
    "soil conditions, recommendations given and their outcomes, "
    "weather impact, yields, and farmer preferences."
)
ALL_MEMORY_TYPES = ["world", "experience", "observation"]


def bank_id_for(farm_id: str) -> str:
    return f"{FARM_PREFIX}{farm_id}"


def farm_id_for(bank_id: str) -> str:
    return bank_id[len(FARM_PREFIX):] if bank_id.startswith(FARM_PREFIX) else bank_id


def build_background(meta: dict) -> str:
    lines = [
        f"Farm name: {meta.get('name', 'Unnamed farm')}",
        f"Location: {meta.get('location', 'unknown')}",
        f"Primary crop: {meta.get('primary_crop', 'unknown')}",
        f"Soil type: {meta.get('soil_type', 'unknown')}",
    ]
    if meta.get("plot_size_acres") is not None:
        lines.append(f"Plot size (acres): {meta['plot_size_acres']}")
    if meta.get("farmer_language"):
        lines.append(f"Farmer language: {meta['farmer_language']}")
    lines.append(META_PREFIX + json.dumps(meta, ensure_ascii=False, sort_keys=True))
    return "\n".join(lines)


def parse_farm(bank_id: str, background: str | None) -> dict:
    meta: dict = {}
    for line in (background or "").splitlines():
        if line.startswith(META_PREFIX):
            try:
                loaded = json.loads(line[len(META_PREFIX):])
                if isinstance(loaded, dict):
                    meta = loaded
            except json.JSONDecodeError:
                logger.warning("Could not parse farm metadata for %s", bank_id)
    farm_id = farm_id_for(bank_id)
    farm = {
        "farm_id": farm_id,
        "bank_id": bank_id,
        "name": meta.get("name") or farm_id,
        "location": meta.get("location", ""),
        "primary_crop": meta.get("primary_crop", ""),
        "soil_type": meta.get("soil_type", ""),
        "plot_size_acres": meta.get("plot_size_acres"),
        "created_at": meta.get("created_at", ""),
        "farmer_language": meta.get("farmer_language", ""),
        "is_demo": bool(meta.get("is_demo", False)),
    }
    farm.update({k: v for k, v in meta.items() if k not in farm})
    farm["bank_id"] = bank_id
    farm["farm_id"] = farm_id
    return farm


def _status_code(exc: Exception) -> int | None:
    for attr in ("status_code", "status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    return None


def _is_transient(exc: Exception) -> bool:
    status = _status_code(exc)
    if status is not None:
        return status == 429 or status >= 500
    name = type(exc).__name__.lower()
    if any(part in name for part in ("timeout", "connection", "network", "apierror")):
        return True
    return isinstance(exc, (TimeoutError, ConnectionError, OSError))


_LOOP: asyncio.AbstractEventLoop | None = None
_LOOP_LOCK = threading.Lock()


def _shared_loop() -> asyncio.AbstractEventLoop:
    """One long-lived event loop for all Hindsight calls.

    The Hindsight client keeps one aiohttp session. A closed or swapped loop
    breaks that session, so every call must run on the same loop. The loop runs
    in a daemon thread, which also makes calls safe from FastAPI worker threads.
    """
    global _LOOP
    with _LOOP_LOCK:
        if _LOOP is None or _LOOP.is_closed():
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, name="hindsight-loop", daemon=True).start()
            _LOOP = loop
        return _LOOP


def _run_sync(coro_factory: Callable[[], Any]) -> Any:
    """Run an async Hindsight coroutine on the shared loop as sync code."""

    async def runner() -> Any:
        return await coro_factory()

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run_coroutine_threadsafe(runner(), _shared_loop()).result()
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, runner()).result()


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


class MemoryStore:
    """Thin, retrying wrapper around the Hindsight client."""

    def __init__(
        self,
        client: Any,
        attempts: int = 3,
        backoff: float = 0.6,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.client = client
        self.attempts = max(1, attempts)
        self.backoff = backoff
        self._sleep = sleep

    # --- low level -------------------------------------------------------

    def _run(self, op: str, fn: Callable[[], Any]) -> Any:
        last: Exception | None = None
        for attempt in range(self.attempts):
            try:
                return fn()
            except AppError:
                raise
            except Exception as exc:  # noqa: BLE001 - translated below
                last = exc
                status = _status_code(exc)
                if status == 404:
                    raise FarmNotFound() from exc
                if status in (401, 403):
                    logger.error("Hindsight %s rejected the API key (status %s)", op, status)
                    raise MemoryAuthError() from exc
                if not _is_transient(exc) or attempt == self.attempts - 1:
                    break
                delay = self.backoff * (2 ** attempt)
                logger.warning("Hindsight %s failed (attempt %d): %s; retry in %.1fs", op, attempt + 1, exc, delay)
                self._sleep(delay)
        logger.error("Hindsight %s failed: %s", op, last)
        raise MemoryUnavailable() from last

    # --- banks -----------------------------------------------------------

    def ensure_bank(self, farm_id: str, meta: dict) -> str:
        """Create or update the farm's bank. Idempotent.

        Hindsight removed the bank background endpoint and folded it into the
        reflect mission. The profile text and FARM_META line live there so they
        can be read back from the bank config.
        """
        bank_id = bank_id_for(farm_id)
        payload = {**meta, "farm_id": farm_id}
        reflect_mission = f"{MISSION}\n\n{build_background(payload)}"
        self._run(
            "ensure_bank",
            lambda: _run_sync(
                lambda: self.client.acreate_bank(
                    bank_id=bank_id,
                    name=payload.get("name") or farm_id,
                    reflect_mission=reflect_mission,
                    disposition_skepticism=3,
                    disposition_literalism=3,
                    disposition_empathy=4,
                    enable_observations=True,
                )
            ),
        )
        return bank_id

    def list_bank_ids(self) -> list[dict]:
        return [b for b in self._list_banks() if (b.get("bank_id") or "").startswith(FARM_PREFIX)]

    def _list_banks(self) -> list[dict]:
        def fetch() -> list[dict]:
            resp = _run_sync(lambda: self.client.banks.list_banks(limit=1000))
            banks = _get(resp, "banks", []) or []
            return [
                {
                    "bank_id": _get(b, "bank_id"),
                    "name": _get(b, "name"),
                    "fact_count": _get(b, "fact_count", 0) or 0,
                }
                for b in banks
            ]

        return self._run("list_banks", fetch)

    def get_profile(self, bank_id: str) -> dict:
        """Read the farm's display name and metadata from current Hindsight endpoints."""

        def fetch() -> dict:
            bank = next((b for b in self._list_banks() if b.get("bank_id") == bank_id), None)
            if bank is None:
                raise FarmNotFound()
            config_resp = _run_sync(lambda: self.client.aget_bank_config(bank_id))
            overrides = _get(config_resp, "overrides", {}) or {}
            config = _get(config_resp, "config", {}) or {}
            mission = overrides.get("reflect_mission") or config.get("reflect_mission") or ""
            return {
                "bank_id": bank_id,
                "name": bank.get("name"),
                "background": mission,
            }

        return self._run("get_profile", fetch)

    # --- memory operations ----------------------------------------------

    def retain(
        self,
        bank_id: str,
        content: str,
        *,
        context: str | None = None,
        timestamp: str | datetime | None = None,
        document_id: str | None = None,
        update_mode: str | None = None,
        tags: list[str] | None = None,
    ) -> str | None:
        kwargs: dict[str, Any] = {
            "bank_id": bank_id,
            "content": content,
            "context": context,
            "document_id": document_id,
            "tags": tags,
            "retain_async": False,
        }
        if timestamp is not None:
            kwargs["timestamp"] = timestamp
        if update_mode is not None:
            kwargs["update_mode"] = update_mode
        resp = self._run("retain", lambda: _run_sync(lambda: self.client.aretain(**kwargs)))
        return _get(resp, "operation_id")

    def recall(
        self,
        bank_id: str,
        query: str,
        *,
        types: list[str] | None = None,
        max_tokens: int = 4096,
    ) -> list[dict]:
        resp = self._run(
            "recall",
            lambda: _run_sync(
                lambda: self.client.arecall(
                    bank_id=bank_id,
                    query=query,
                    types=types or ALL_MEMORY_TYPES,
                    max_tokens=max_tokens,
                    budget="mid",
                )
            ),
        )
        results = []
        for item in _get(resp, "results", []) or []:
            results.append(
                {
                    "id": _get(item, "id"),
                    "text": _get(item, "text", "") or "",
                    "type": _get(item, "type") or "world",
                    "context": _get(item, "context") or "",
                    "occurred": _get(item, "occurred_start") or _get(item, "mentioned_at") or "",
                }
            )
        return [r for r in results if r["text"]]

    def reflect(self, bank_id: str, query: str, *, budget: str = "low") -> str:
        resp = self._run(
            "reflect",
            lambda: _run_sync(lambda: self.client.areflect(bank_id=bank_id, query=query, budget=budget)),
        )
        return (_get(resp, "text", "") or "").strip()

    def list_memories(
        self,
        bank_id: str,
        *,
        type: str | None = None,  # noqa: A002 - matches Hindsight parameter name
        limit: int = 100,
    ) -> list[dict]:
        resp = self._run(
            "list_memories",
            lambda: _run_sync(lambda: self.client.alist_memories(bank_id=bank_id, type=type, limit=limit)),
        )
        items = []
        for item in _get(resp, "items", []) or []:
            items.append(
                {
                    "id": _get(item, "id"),
                    "text": _get(item, "text", "") or "",
                    "type": _get(item, "fact_type") or type or "world",
                    "context": _get(item, "context") or "",
                    "occurred": _get(item, "occurred_start") or _get(item, "mentioned_at") or "",
                }
            )
        return [i for i in items if i["text"]]

    def close(self) -> None:
        try:
            if hasattr(self.client, "aclose"):
                _run_sync(self.client.aclose)
            else:
                self.client.close()
        except Exception:  # noqa: BLE001
            logger.debug("Ignoring error while closing Hindsight client", exc_info=True)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
