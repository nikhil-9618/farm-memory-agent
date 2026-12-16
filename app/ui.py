"""Streamlit frontend for Farm Memory Agent.

Run: streamlit run app/ui.py
Set FMA_API_URL to use the FastAPI backend. Leave it empty to run in-process.
"""

from __future__ import annotations

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from app.backend import BackendError, LocalBackend, RemoteBackend  # noqa: E402
from app.config import ConfigError, load_settings  # noqa: E402
from app.demo_data import RICH_FARM_ID  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.factory import build_service  # noqa: E402
from app.service import is_know_command  # noqa: E402

st.set_page_config(page_title="Farm Memory Agent", page_icon="🌱", layout="wide")

TYPE_ORDER = ["world", "experience", "observation"]
TYPE_LABELS = {
    "world": "Facts about the farm",
    "experience": "Actions, advice and outcomes",
    "observation": "Consolidated patterns",
}
QUICK_PROMPTS = [
    "Should I apply urea now?",
    "Why was last season's yield better?",
    "What do you know about this farm?",
]


@st.cache_resource
def get_backend() -> LocalBackend | RemoteBackend:
    api_url = (os.getenv("FMA_API_URL") or "").strip()
    if api_url:
        return RemoteBackend(api_url)
    settings = load_settings(require_keys=True)
    return LocalBackend(build_service(settings))


def farm_label(farm: dict) -> str:
    bits = [farm.get("name") or farm["farm_id"]]
    if farm.get("location"):
        bits.append(farm["location"])
    return " — ".join(bits)


def format_know(know: dict) -> str:
    total = know.get("total", 0)
    if not total:
        return (
            "I have no saved memories for this farm yet. "
            "Tell me about your soil, crop and past results, and I will remember them for next time."
        )
    parts = []
    summary = (know.get("summary") or "").strip()
    if summary:
        parts.append(summary)
    groups = know.get("groups", {})
    for kind in TYPE_ORDER:
        items = groups.get(kind, [])
        if not items:
            continue
        parts.append(f"**{TYPE_LABELS[kind]}**")
        for item in items[:12]:
            when = str(item.get("occurred") or "")[:10]
            suffix = f" ({when})" if when else ""
            parts.append(f"- {item.get('text', '')}{suffix}")
    return "\n\n".join(parts) if parts else "Saved memories exist, but no summary is available right now."


def flatten_know(know: dict) -> list[dict]:
    items: list[dict] = []
    for kind in TYPE_ORDER:
        items.extend(know.get("groups", {}).get(kind, []))
    return items


def render_memory_items(items: list[dict], empty_text: str) -> None:
    if not items:
        st.caption(empty_text)
        return
    grouped: dict[str, list[dict]] = {k: [] for k in TYPE_ORDER}
    for item in items:
        grouped.setdefault(item.get("type") or "world", []).append(item)
    for kind in TYPE_ORDER:
        group = grouped.get(kind, [])
        if not group:
            continue
        with st.expander(f"{TYPE_LABELS[kind]} ({len(group)})", expanded=kind == "experience"):
            for item in group:
                when = str(item.get("occurred") or "")[:10]
                line = f"- {item.get('text', '')}"
                if when:
                    line += f"  \n  _{when}_"
                if item.get("context"):
                    line += f" · {item['context']}"
                st.markdown(line)


try:
    backend = get_backend()
except ConfigError as exc:
    st.error(f"Configuration error: {exc}")
    st.stop()

st.title("🌱 Farm Memory Agent")
st.caption("A crop advisor that remembers your farm, season after season.")

flash = st.session_state.pop("_flash", None)
if flash:
    st.success(flash)

try:
    farms = backend.list_farms()
except AppError as exc:
    farms = []
    st.error(exc.message)

# ---------------------------------------------------------------------------
# Sidebar: farm selector, demo button, new farm form
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("Your farms")
    selected_id: str | None = None

    if farms:
        farm_ids = [f["farm_id"] for f in farms]
        pending = st.session_state.pop("_pending_farm", None)
        if pending in farm_ids:
            st.session_state["farm_selector"] = pending
        if st.session_state.get("farm_selector") not in farm_ids:
            st.session_state["farm_selector"] = farm_ids[0]
        selected_id = st.selectbox(
            "Select farm",
            farm_ids,
            format_func=lambda fid: farm_label(next(f for f in farms if f["farm_id"] == fid)),
            key="farm_selector",
        )
    else:
        st.caption("No farms yet. Load the demo farms or create a farm below.")

    if isinstance(backend, RemoteBackend):
        st.text_input("Seed token (for demo load)", type="password", key="seed_token")

    if st.button("Load demo farms", key="load_demo", use_container_width=True):
        try:
            with st.spinner("Loading demo farms and memories..."):
                result = backend.seed(st.session_state.get("seed_token"))
            st.session_state["_pending_farm"] = RICH_FARM_ID
            st.session_state["_flash"] = (
                f"Demo loaded: {len(result.get('farms', []))} farms and "
                f"{result.get('memories', 0)} seed memories."
            )
            st.rerun()
        except AppError as exc:
            st.error(exc.message)

    st.divider()
    with st.form("new_farm", clear_on_submit=True):
        st.subheader("Add a farm")
        name = st.text_input("Farm name", placeholder="e.g. Ramesh Paddy Plot")
        location = st.text_input("Location", placeholder="e.g. Nalgonda, Telangana")
        crop = st.selectbox("Primary crop", ["paddy", "cotton", "other"])
        soil = st.text_input("Soil type", placeholder="e.g. red sandy loam")
        acres = st.number_input("Plot size in acres (optional)", min_value=0.0, step=0.5, value=0.0)
        submitted = st.form_submit_button("Create farm", use_container_width=True)

    if submitted:
        if not name.strip() or not location.strip() or not soil.strip():
            st.error("Enter farm name, location and soil type.")
        else:
            try:
                with st.spinner("Creating farm..."):
                    created = backend.create_farm(
                        name=name,
                        location=location,
                        crop=crop,
                        soil_type=soil,
                        plot_size_acres=acres if acres > 0 else None,
                    )
                st.session_state["_pending_farm"] = created["farm_id"]
                st.session_state["_flash"] = f"Farm created: {created['name']}."
                st.rerun()
            except AppError as exc:
                st.error(exc.message)

    st.divider()
    st.caption(
        "Each farm has its own memory bank. Advice on one farm never sees another farm's data."
    )

if not selected_id:
    st.info("Load the demo farms from the sidebar, or add your own farm to start.")
    st.stop()

farm = next((f for f in farms if f["farm_id"] == selected_id), None)
if farm is None:
    st.warning("Select a farm from the sidebar.")
    st.stop()

profile_bits = [b for b in [
    farm.get("location"),
    farm.get("primary_crop"),
    farm.get("soil_type"),
    f"{farm.get('plot_size_acres')} acres" if farm.get("plot_size_acres") else "",
] if b]
st.markdown(f"**{farm.get('name')}**")
if profile_bits:
    st.caption(" · ".join(profile_bits))

chats: dict = st.session_state.setdefault("chats", {})
messages: list[dict] = chats.setdefault(selected_id, [])
memory_cache: dict = st.session_state.setdefault("memory_cache", {})
last_recalled: dict = st.session_state.setdefault("last_recalled", {})

tab_chat, tab_memory = st.tabs(["💬 Chat", "🧠 Farm Memory"])

# ---------------------------------------------------------------------------
# Chat tab
# ---------------------------------------------------------------------------
with tab_chat:
    quick_clicked = None
    if not messages:
        st.caption(
            "Ask a question about this farm. The advisor recalls this farm's saved memories, "
            "answers with them, then saves the new turn."
        )
        cols = st.columns(len(QUICK_PROMPTS))
        for i, (col, quick) in enumerate(zip(cols, QUICK_PROMPTS)):
            if col.button(quick, key=f"quick_prompt_{i}", use_container_width=True):
                quick_clicked = quick

    for message in messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("meta"):
                st.caption(message["meta"])

    typed = st.chat_input("Ask about your farm...")
    prompt = typed or quick_clicked

    if prompt:
        if is_know_command(prompt):
            try:
                with st.spinner("Reading this farm's memory..."):
                    know = backend.know(selected_id)
                messages.append({"role": "user", "content": prompt})
                messages.append({
                    "role": "assistant",
                    "content": format_know(know),
                    "meta": f"{know.get('total', 0)} saved memories on this farm",
                })
                memory_cache[selected_id] = {
                    "summary": know.get("summary", ""),
                    "items": flatten_know(know),
                }
                st.rerun()
            except AppError as exc:
                st.error(exc.message)
        else:
            history = [
                {"role": m["role"], "content": m["content"]}
                for m in messages
                if m["role"] in ("user", "assistant")
            ][-10:]
            try:
                with st.spinner("Checking this farm's memory..."):
                    result = backend.chat(selected_id, prompt, history=history)
            except AppError as exc:
                st.error(exc.message)
                result = None
            if result is not None:
                meta_bits = [
                    f"Recalled {result.get('recalled_count', 0)} memories",
                    f"{result.get('latency_ms', 0) / 1000:.1f}s",
                    "saved to memory" if result.get("retained") else "not saved to memory",
                ]
                messages.append({"role": "user", "content": prompt})
                messages.append({
                    "role": "assistant",
                    "content": result["reply"],
                    "meta": " · ".join(meta_bits),
                })
                last_recalled[selected_id] = result.get("recalled", [])
                st.rerun()

# ---------------------------------------------------------------------------
# Memory tab
# ---------------------------------------------------------------------------
with tab_memory:
    col_a, col_b = st.columns(2)
    refresh_clicked = col_a.button("Load / refresh memories", key="refresh_memories", use_container_width=True)
    know_clicked = col_b.button("What do you know about this farm?", key="know_memory_tab", use_container_width=True)

    if refresh_clicked:
        try:
            with st.spinner("Loading saved memories..."):
                items = backend.memories(selected_id, limit=200)
            memory_cache[selected_id] = {"summary": "", "items": items}
        except AppError as exc:
            st.error(exc.message)
    elif know_clicked:
        try:
            with st.spinner("Reading and synthesizing this farm's memory..."):
                know = backend.know(selected_id)
            memory_cache[selected_id] = {
                "summary": know.get("summary", ""),
                "items": flatten_know(know),
            }
        except AppError as exc:
            st.error(exc.message)

    cache = memory_cache.get(selected_id)
    if cache is None:
        st.caption("Press 'Load / refresh memories' to see what this farm remembers.")
    else:
        items = cache.get("items", [])
        st.markdown(f"**Saved memories: {len(items)}**")
        if cache.get("summary"):
            st.info(cache["summary"])
        render_memory_items(items, "No saved memories yet for this farm.")

    recalled = last_recalled.get(selected_id) or []
    if recalled:
        st.divider()
        st.markdown(f"**Recalled for your last question ({len(recalled)})**")
        render_memory_items(recalled, "Nothing relevant was recalled.")
