"""Chat page: conversation, live agent activity, plan and document attachments."""

from __future__ import annotations

from html import escape
from typing import Any

import streamlit as st

from components import api_client as api
from components.state import clear_chat, new_conversation, queue_prompt, show_flash
from components.widgets import (
    badge, html, kv_rows, page_header, plan_card, render_trace_details, thinking, timeline, tool_chips,
)

SUGGESTIONS = [
    ("🧮", "Calculate", "What is (1250 * 18%) + sqrt(144)?"),
    ("📅", "Dates", "How many days until 2027-01-01?"),
    ("🗂️", "Plan", "Create a step-by-step plan to research Docker, then write a Dockerfile, then deploy the container"),
    ("🌐", "Research", "Search the web for the latest stable Python release"),
]


def _load_conversation() -> dict[str, Any] | None:
    conv_id = st.session_state.conv_id
    if not conv_id:
        return None
    try:
        return api.get_conversation(conv_id)
    except api.ApiError as exc:
        if exc.status == 404:
            new_conversation()
            st.session_state.flash = ("info", "That conversation no longer exists.")
            st.rerun()
        st.error(str(exc))
        return None


def _render_message(msg: dict[str, Any]) -> None:
    avatar = "🧑" if msg["role"] == "user" else "🛰️"
    with st.chat_message(msg["role"], avatar=avatar):
        if msg["role"] == "assistant" and msg.get("trace"):
            html(tool_chips(msg["trace"]))
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_trace_details(msg.get("trace") or [])


def _empty_state() -> None:
    html(
        '<div class="hero"><div class="hero-orb">🛰️</div><h1>What can I help you get done?</h1>'
        "<p>Atlas plans multi-step tasks, calls tools, researches the web, analyzes your documents "
        "and remembers the conversation.</p></div>"
    )
    labels = {
        "Calculate": "What is (1250 × 18%) + √144?",
        "Dates": "How many days until 2027-01-01?",
        "Plan": "Plan: research Docker → Dockerfile → deploy",
        "Research": "Search for the latest Python release",
    }
    for row in (SUGGESTIONS[:2], SUGGESTIONS[2:]):
        for col, (icon, title, prompt) in zip(st.columns(2), row):
            with col:
                st.button(f"{icon}  {labels[title]}", key=f"sugg_{title}", on_click=queue_prompt,
                          args=(prompt,), width="stretch", help=prompt)


def _upload_widget(conv_id: str | None) -> None:
    uploaded = st.file_uploader(
        "Attach a PDF or TXT", type=["pdf", "txt"], key=f"uploader_{st.session_state.upload_nonce}",
        help="Documents are private to this conversation.",
    )
    if uploaded is not None:
        with st.spinner(f"Extracting text from {uploaded.name}…"):
            try:
                result = api.upload_document(uploaded.name, uploaded.getvalue(), uploaded.type, conv_id)
            except api.ApiError as exc:
                st.session_state.flash = ("error", f"Upload failed: {exc}")
            else:
                st.session_state.conv_id = result["conversation_id"]
                doc = result["document"]
                st.session_state.flash = (
                    "success", f"Uploaded **{doc['filename']}** ({doc['char_count']:,} characters). "
                               "Ask me to summarize it or answer questions about it.")
        st.session_state.upload_nonce += 1
        st.rerun()


def _side_panel(conv: dict[str, Any] | None, health: dict | None) -> None:
    messages = conv["messages"] if conv else []
    last = next((m for m in reversed(messages) if m["role"] == "assistant"), None)
    meta = st.session_state.last_meta

    status = badge("Idle", "ok", dot=True) if health else badge("Offline", "err", dot=True)
    rows = []
    if meta:
        rows = [
            ("Model", f"<code>{escape(meta['model'])}</code>"),
            ("Agent steps", str(meta["steps"])),
            ("Tool calls", str(meta["tool_calls"])),
            ("Stop reason", escape(meta["stop_reason"].replace("_", " "))),
            ("Latency", f"{meta['duration_ms'] / 1000:.2f}s"),
        ]
    html(
        f'<div class="card"><div class="card-title"><span>Agent activity</span>{status}</div>'
        f'{kv_rows(rows) if rows else ""}'
        f'<div style="margin-top:{".7rem" if rows else "0"}">'
        f'{timeline(last["trace"]) if last else "<div class=tl-body>Send a message to see the agent reason and act.</div>"}'
        "</div></div>"
    )
    html(plan_card(conv["plan"] if conv else None))

    docs = conv["documents"] if conv else []
    doc_list = "".join(
        f'<div class="kv"><span>📄 {escape(d["filename"])}</span><span>{d["char_count"]:,} chars</span></div>'
        for d in docs
    ) or '<div class="tl-body">No documents attached to this conversation.</div>'
    html(f'<div class="card"><div class="card-title">Documents</div>{doc_list}</div>')
    _upload_widget(st.session_state.conv_id)


def render_chat_page(health: dict | None) -> None:
    conv = _load_conversation()
    title = conv["title"] if conv else "New conversation"
    mode_badge = ""
    if health:
        mode_badge = badge("Mock mode", "warn") if health["mode"] == "mock" else badge("LLM connected", "accent")

    head_col, btn_col = st.columns([5, 1.2], vertical_alignment="bottom")
    with head_col:
        page_header(title, "Research & task assistant with tool calling and memory", mode_badge)
    with btn_col:
        st.button("🗑️  Clear chat", on_click=clear_chat, disabled=conv is None, width="stretch",
                  help="Delete this conversation and its documents")
    show_flash()
    if health is None:
        st.error(f"The backend is unreachable at `{api.BACKEND_URL}`. Start it, then refresh this page.")

    chat_col, side_col = st.columns([2.3, 1], gap="large")
    with side_col:
        _side_panel(conv, health)

    prompt = st.chat_input("Ask Atlas to research, calculate, plan or analyze a document…",
                           disabled=health is None, max_chars=8000)
    if st.session_state.pending_prompt and not prompt:
        prompt = st.session_state.pending_prompt
    st.session_state.pending_prompt = None

    with chat_col:
        messages = conv["messages"] if conv else []
        if not messages and not prompt:
            _empty_state()
        for msg in messages:
            _render_message(msg)

        if prompt:
            with st.chat_message("user", avatar="🧑"):
                st.markdown(prompt)
            loader = st.empty()
            loader.markdown(thinking(), unsafe_allow_html=True)
            try:
                result = api.chat(prompt, st.session_state.conv_id)
            except api.ApiError as exc:
                loader.empty()
                st.session_state.flash = ("error", f"Agent error: {exc}")
                if exc.status == 404:
                    new_conversation()
            else:
                st.session_state.conv_id = result["conversation_id"]
                st.session_state.last_meta = {
                    k: result[k] for k in ("model", "steps", "tool_calls", "stop_reason", "duration_ms")
                }
            st.rerun()
