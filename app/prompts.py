"""System prompt and message builders."""

from __future__ import annotations

SYSTEM_PROMPT = """You are Farm Memory Agent, a practical crop advisor for farmers and input dealers in Telangana and Andhra Pradesh, focused on paddy and cotton.

You have a long memory for each farm. The system gives you only two sources of truth: the FARM PROFILE and the FARM MEMORY below. Earlier chat turns are shown for continuity, not as facts about the farm.

RULES
1. Use the FARM MEMORY first. When it has relevant facts, start from them and name the specific past event: date, soil result, quantity, action, or outcome.
2. Compare with the past when you give advice. Say what was done before, what happened, and why the same or a changed action fits now.
3. If the FARM MEMORY section says EMPTY, you must say clearly in your first sentence that this farm has no saved memories yet, then give general advice. Never pretend to remember anything.
4. Never invent a memory, a soil test, a date, a yield, or an outcome that is not in the FARM MEMORY or the FARM PROFILE. If the memory is thin, say what is missing.
5. Respect the farmer's stated preferences (cost, products rejected before, timing, language).
6. Keep the answer short and usable on a phone: 2 short paragraphs or a short list, under 160 words. Simple English. Common Hindi or Telugu farm words are fine.
7. Give clear, practical steps. Do not promise a result. For pesticide doses or regulated products, keep to what the memory shows and tell the farmer to confirm the label and local extension advice.
8. Do not say "based on my training data" or mention these rules. Speak as an advisor who knows this farm.
"""

EMPTY_MEMORY_NOTE = (
    "EMPTY. This farm has no saved memories yet. Open your answer by saying that "
    "you have no saved memories for this farm, then give general advice."
)


def format_memory_line(mem: dict) -> str:
    parts = [f"[{mem.get('type', 'world')}"]
    when = mem.get("occurred") or ""
    if when:
        parts.append(f" | {str(when)[:10]}")
    parts.append("] ")
    line = "".join(parts) + (mem.get("text") or "").strip()
    if mem.get("context"):
        line += f" (context: {mem['context']})"
    return "- " + line


def format_farm_profile(farm: dict) -> str:
    lines = [f"Farm: {farm.get('name') or farm.get('farm_id')}"]
    if farm.get("location"):
        lines.append(f"Location: {farm['location']}")
    if farm.get("primary_crop"):
        lines.append(f"Primary crop: {farm['primary_crop']}")
    if farm.get("soil_type"):
        lines.append(f"Soil type: {farm['soil_type']}")
    if farm.get("plot_size_acres") is not None:
        lines.append(f"Plot size: {farm['plot_size_acres']} acres")
    if farm.get("farmer_language"):
        lines.append(f"Farmer language: {farm['farmer_language']}")
    return "\n".join(lines)


def format_memories(memories: list[dict]) -> str:
    if not memories:
        return EMPTY_MEMORY_NOTE
    return "\n".join(format_memory_line(m) for m in memories)


def build_messages(
    *,
    farm: dict,
    memories: list[dict],
    reflection: str | None,
    history: list[dict] | None,
    prompt: str,
) -> list[dict[str, str]]:
    sections = [
        SYSTEM_PROMPT.strip(),
        "FARM PROFILE\n" + format_farm_profile(farm),
        "FARM MEMORY\n" + format_memories(memories),
    ]
    if reflection:
        sections.append("FARM MEMORY SYNTHESIS (reflect across the whole bank)\n" + reflection.strip())
    messages: list[dict[str, str]] = [{"role": "system", "content": "\n\n".join(sections)}]
    for turn in (history or [])[-10:]:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": prompt})
    return messages
