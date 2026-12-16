"""Dev-only preview backend.

Runs the real FastAPI app and the real FarmService with local stand-ins for the
two external services (Hindsight and Groq). Use this only to click through the
UI before API keys are set. Never deploy this file.

Run:
    ADMIN_SEED_TOKEN=devpreview .venv/bin/uvicorn dev_preview:app --port 8000
    FMA_API_URL=http://127.0.0.1:8000 .venv/bin/streamlit run app/ui.py
"""

from __future__ import annotations

import json
import os
import pathlib
import re
from typing import Any

from app.api import create_app
from app.errors import FarmNotFound
from app.memory import ALL_MEMORY_TYPES, bank_id_for, build_background, farm_id_for
from app.service import FarmService

STORE_PATH = pathlib.Path(os.getenv("FMA_DEV_STORE", "/tmp/fma_dev_store.json"))
STOP_WORDS = {
    "a", "about", "am", "an", "and", "are", "as", "at", "be", "by", "can", "do", "for",
    "from", "has", "have", "how", "i", "in", "is", "it", "me", "my", "now", "of", "on",
    "or", "should", "so", "that", "the", "this", "to", "was", "we", "what", "when",
    "why", "will", "with", "you", "your",
}


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in STOP_WORDS and len(t) > 1}


class DevMemory:
    """File-backed stand-in with the same methods as MemoryStore."""

    def __init__(self, path: pathlib.Path):
        self.path = path
        self.banks: dict[str, dict] = {}
        self._next_id = 1
        if path.exists():
            try:
                saved = json.loads(path.read_text())
                self.banks = saved.get("banks", {})
                self._next_id = int(saved.get("next_id", 1))
            except (ValueError, OSError):
                self.banks = {}

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps({"banks": self.banks, "next_id": self._next_id}))
        except OSError:
            pass

    def _bank(self, bank_id: str) -> dict:
        if bank_id not in self.banks:
            raise FarmNotFound()
        return self.banks[bank_id]

    def ensure_bank(self, farm_id: str, meta: dict) -> str:
        bank_id = bank_id_for(farm_id)
        payload = {**meta, "farm_id": farm_id}
        existing = self.banks.get(bank_id, {})
        self.banks[bank_id] = {
            "name": payload.get("name") or farm_id,
            "background": build_background(payload),
            "memories": existing.get("memories", []),
        }
        self._save()
        return bank_id

    def list_bank_ids(self) -> list[dict]:
        return [
            {"bank_id": bid, "name": b.get("name"), "fact_count": len(b.get("memories", []))}
            for bid, b in sorted(self.banks.items())
        ]

    def get_profile(self, bank_id: str) -> dict:
        bank = self._bank(bank_id)
        return {"bank_id": bank_id, "name": bank.get("name"), "background": bank.get("background", "")}

    def retain(
        self,
        bank_id: str,
        content: str,
        *,
        context: str | None = None,
        timestamp: Any = None,
        document_id: str | None = None,
        update_mode: str | None = None,
        tags: list[str] | None = None,
    ) -> str:
        bank = self._bank(bank_id)
        items = bank.setdefault("memories", [])
        if document_id and update_mode == "replace":
            items[:] = [m for m in items if m.get("document_id") != document_id]
        self._next_id += 1
        items.append(
            {
                "id": f"mem-{self._next_id}",
                "text": content,
                "type": "experience",
                "context": context or "",
                "occurred": str(timestamp or ""),
                "document_id": document_id,
                "tags": tags or [],
            }
        )
        self._save()
        return f"op-{self._next_id}"

    def recall(self, bank_id: str, query: str, *, types: list[str] | None = None, max_tokens: int = 4096) -> list[dict]:
        bank = self._bank(bank_id)
        wanted = types or ALL_MEMORY_TYPES
        q = _tokens(query)
        scored = []
        for item in bank.get("memories", []):
            if item.get("type") not in wanted:
                continue
            score = len(q & _tokens(item.get("text", "") + " " + item.get("context", "")))
            if score:
                scored.append((score, item))
        scored.sort(key=lambda pair: (-pair[0], pair[1].get("occurred", "")), reverse=False)
        return [self._public(m) for _, m in scored[:6]]

    def reflect(self, bank_id: str, query: str, *, budget: str = "low") -> str:
        bank = self._bank(bank_id)
        items = bank.get("memories", [])
        if not items:
            return ""
        q = _tokens(query)
        ranked = sorted(items, key=lambda m: -len(q & _tokens(m.get("text", ""))))
        lines = [m["text"].split(".")[0].strip() for m in ranked[:4]]
        return "Key points from this farm's memory: " + "; ".join(lines) + "."

    def list_memories(self, bank_id: str, *, type: str | None = None, limit: int = 100) -> list[dict]:
        bank = self._bank(bank_id)
        items = bank.get("memories", [])
        if type:
            items = [m for m in items if m.get("type") == type]
        ordered = sorted(items, key=lambda m: m.get("occurred", ""), reverse=True)
        return [self._public(m) for m in ordered[:limit]]

    @staticmethod
    def _public(item: dict) -> dict:
        return {
            "id": item.get("id"),
            "text": item.get("text", ""),
            "type": item.get("type", "world"),
            "context": item.get("context", ""),
            "occurred": item.get("occurred", ""),
        }

    def close(self) -> None:
        self._save()


class DevLLM:
    """Reads the memory block the real prompts module built and answers from it."""

    def chat(self, messages: list[dict[str, str]]) -> str:
        system = messages[0]["content"] if messages else ""
        prompt = messages[-1]["content"] if messages else ""
        memory_block = system.split("FARM MEMORY\n", 1)[-1].split("FARM MEMORY SYNTHESIS", 1)[0]
        lines = [ln.strip("-").strip() for ln in memory_block.splitlines() if ln.strip().startswith("- [")]
        if "EMPTY. This farm has no saved memories yet" in system or not lines:
            return (
                "I have no saved memories for this farm yet. "
                "As general advice, check your soil test and apply nitrogen after rain or irrigation. "
                f"(You asked: {prompt})"
            )
        picked = []
        for line in lines:
            text = re.sub(r"^\[[^]]+\]\s*", "", line).strip()
            first = text.split(".")[0].strip()
            if first and first not in picked:
                picked.append(first)
            if len(picked) == 4:
                break
        body = " | ".join(picked)
        return f"From this farm's saved memory: {body}."
        # Note: the reply is local preview text, not a Groq answer.


def build_dev_service() -> FarmService:
    return FarmService(memory=DevMemory(STORE_PATH), llm=DevLLM())


app = create_app(service=build_dev_service())
