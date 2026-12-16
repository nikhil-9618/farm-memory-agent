"""Farm Memory Agent core service: farm management and the chat loop."""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from . import demo_data
from .errors import AppError, BadRequest, FarmNotFound
from .memory import ALL_MEMORY_TYPES, MemoryStore, bank_id_for, parse_farm, utc_now_iso
from .prompts import build_messages

logger = logging.getLogger(__name__)

GREETING_WORDS = {
    "hi", "hello", "hey", "namaste", "namaskaram", "thanks", "thank you", "thankyou",
    "ok", "okay", "bye", "good morning", "good afternoon", "good evening",
    "yes", "no", "hmm", "test",
}
KNOW_PHRASES = (
    "what do you know", "what do you remember", "what have you learned",
    "what have you learnt", "show my memories", "show memories",
)
REFLECT_KEYWORDS = {
    "reflect", "pattern", "patterns", "compare", "comparison", "trend", "overall",
    "learned", "learnt", "history", "why", "change", "changed", "summary",
    "summarize", "summarise", "season", "seasons", "know", "remember",
}
KNOW_QUERY = (
    "Summarize what is known about this farm: soil conditions, crop history, "
    "recommendations given and their outcomes, and farmer preferences."
)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def is_know_command(prompt: str) -> bool:
    text = _normalize(prompt)
    return any(phrase in text for phrase in KNOW_PHRASES)


def wants_reflection(prompt: str) -> bool:
    words = set(re.findall(r"[a-z]+", _normalize(prompt)))
    return bool(words & REFLECT_KEYWORDS)


def is_memorable(prompt: str) -> bool:
    """Heuristic: would this turn change what we say tomorrow?"""
    text = _normalize(prompt)
    if len(text) < 3:
        return False
    letters = re.sub(r"[^a-z\s]", "", text).strip()
    if letters in GREETING_WORDS:
        return False
    if is_know_command(prompt):
        return False
    return True


class FarmService:
    def __init__(self, memory: MemoryStore, llm: Any):
        self.memory = memory
        self.llm = llm

    # --- farms -----------------------------------------------------------

    def list_farms(self) -> list[dict]:
        banks = self.memory.list_bank_ids()
        if not banks:
            return []

        def load(item: dict) -> dict | None:
            try:
                profile = self.memory.get_profile(item["bank_id"])
            except FarmNotFound:
                return None
            return parse_farm(item["bank_id"], profile.get("background"))

        with ThreadPoolExecutor(max_workers=min(6, len(banks))) as pool:
            farms = [f for f in pool.map(load, banks) if f]
        farms.sort(key=lambda f: (f.get("created_at") or "", f.get("name") or ""))
        return farms

    def get_farm(self, farm_id: str) -> dict:
        farm_id = (farm_id or "").strip()
        if not farm_id:
            raise BadRequest("farm_id is required.")
        profile = self.memory.get_profile(bank_id_for(farm_id))
        farm = parse_farm(bank_id_for(farm_id), profile.get("background"))
        if not farm.get("created_at"):
            farm["created_at"] = ""
        return farm

    def _new_farm_id(self, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "farm"
        existing = {f["farm_id"] for f in self.list_farms()}
        candidate = base
        suffix = 2
        while candidate in existing:
            candidate = f"{base}_{suffix}"
            suffix += 1
        return candidate

    def create_farm(
        self,
        *,
        name: str,
        location: str,
        crop: str,
        soil_type: str,
        plot_size_acres: float | None = None,
        farmer_language: str = "",
        farm_id: str | None = None,
        is_demo: bool = False,
    ) -> dict:
        clean = {
            "name": (name or "").strip(),
            "location": (location or "").strip(),
            "primary_crop": (crop or "").strip(),
            "soil_type": (soil_type or "").strip(),
        }
        missing = [k for k, v in clean.items() if not v]
        if missing:
            raise BadRequest(f"Missing farm field(s): {', '.join(missing)}.")
        if plot_size_acres is not None and plot_size_acres <= 0:
            raise BadRequest("plot_size_acres must be greater than zero.")

        if farm_id:
            fid = re.sub(r"[^a-z0-9_]+", "_", farm_id.strip().lower()).strip("_")
            if not fid:
                raise BadRequest("farm_id has no usable characters.")
        else:
            fid = self._new_farm_id(clean["name"])

        meta = {
            "farm_id": fid,
            "bank_id": bank_id_for(fid),
            **clean,
            "plot_size_acres": plot_size_acres,
            "created_at": utc_now_iso(),
            "farmer_language": (farmer_language or "").strip(),
            "is_demo": is_demo,
        }
        self.memory.ensure_bank(fid, meta)
        return meta

    # --- chat loop -------------------------------------------------------

    def chat(
        self,
        farm_id: str,
        prompt: str,
        history: list[dict] | None = None,
        *,
        allow_retain: bool = True,
    ) -> dict:
        """Run recall -> (reflect) -> LLM -> retain for one user turn."""
        prompt = (prompt or "").strip()
        if not prompt:
            raise BadRequest("prompt must not be empty.")
        if len(prompt) > 2000:
            raise BadRequest("prompt is too long (max 2000 characters).")

        farm = self.get_farm(farm_id)
        bank_id = farm["bank_id"]
        history = history or []
        started = time.perf_counter()

        # 1. Recall relevant memories for this question.
        recalled = self.memory.recall(bank_id, prompt, types=ALL_MEMORY_TYPES, max_tokens=4096)

        # 2. Reflect when the question asks for synthesis across the farm's memory.
        reflection = None
        if recalled and wants_reflection(prompt):
            try:
                reflection = self.memory.reflect(bank_id, prompt) or None
            except AppError as exc:
                logger.warning("Reflect skipped for %s: %s", farm_id, exc)
                reflection = None

        # 3. Answer with recalled memory + reflection + farm profile.
        messages = build_messages(
            farm=farm,
            memories=recalled,
            reflection=reflection,
            history=history,
            prompt=prompt,
        )
        reply = self.llm.chat(messages)  # raises LLMUnavailable; nothing is retained on failure

        # 4. Retain the turn for future turns.
        retained = False
        operation_id = None
        last_user = next((t.get("content") for t in reversed(history) if t.get("role") == "user"), None)
        repeated = last_user is not None and _normalize(last_user) == _normalize(prompt)
        if allow_retain and not repeated and is_memorable(prompt):
            try:
                operation_id = self.memory.retain(
                    bank_id,
                    content=f"Farmer asked: {prompt}\nAdvisor replied: {reply}",
                    context=f"Advisory chat with {farm.get('name') or farm_id}",
                    timestamp=utc_now_iso(),
                )
                retained = True
            except AppError as exc:
                logger.warning("Retain failed for %s: %s", farm_id, exc)

        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "reply": reply,
            "recalled_count": len(recalled),
            "retained": retained,
            "memory_id": operation_id,
            "latency_ms": latency_ms,
            "recalled": recalled,
            "reflection": reflection,
        }

    # --- memory views ----------------------------------------------------

    def memories(self, farm_id: str, type: str | None = None, limit: int = 100) -> list[dict]:  # noqa: A002
        if type is not None and type not in ALL_MEMORY_TYPES:
            raise BadRequest("type must be one of: world, experience, observation.")
        limit = max(1, min(int(limit or 100), 500))
        return self.memory.list_memories(bank_id_for((farm_id or "").strip()), type=type, limit=limit)

    def know(self, farm_id: str) -> dict:
        """'What do you know about this farm?': group memories and synthesize."""
        farm = self.get_farm(farm_id)
        items = self.memory.list_memories(farm["bank_id"], limit=300)
        groups: dict[str, list[dict]] = {t: [] for t in ALL_MEMORY_TYPES}
        for item in items:
            groups.setdefault(item.get("type") or "world", []).append(item)
        total = len(items)
        summary = ""
        if total:
            try:
                summary = self.memory.reflect(farm["bank_id"], KNOW_QUERY)
            except AppError as exc:
                logger.warning("Reflect failed in know() for %s: %s", farm_id, exc)
        return {
            "farm_id": farm["farm_id"],
            "summary": summary,
            "total": total,
            "observations": groups.get("observation", []),
            "groups": groups,
        }

    # --- demo seed -------------------------------------------------------

    def seed(self) -> dict:
        """Create demo farms and seed the rich farm. Safe to run again."""
        for farm in demo_data.DEMO_FARMS:
            self.memory.ensure_bank(farm["farm_id"], dict(farm))
        retained = 0
        for item in demo_data.DEMO_MEMORIES:
            self.memory.retain(
                bank_id_for(item["farm_id"]),
                content=item["content"],
                context=item.get("context"),
                timestamp=item["timestamp"],
                document_id=item["document_id"],
                update_mode="replace",
                tags=["seed"],
            )
            retained += 1
        return {
            "status": "seeded",
            "farms": [f["farm_id"] for f in demo_data.DEMO_FARMS],
            "memories": retained,
        }
