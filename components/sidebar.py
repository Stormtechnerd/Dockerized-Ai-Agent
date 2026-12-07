"""Sidebar: brand, navigation, conversation history, backend status and theme."""

from __future__ import annotations

from html import escape

import streamlit as st

from components import api_client as api
from components.state import PAGES, new_conversation, open_conversation, toggle_theme
from components.widgets import badge, html


@st.cache_data(ttl=5, show_spinner=False)
def cached_health() -> dict | None:
    try:
        return api.health()
    except api.ApiError:
        return None


def render_sidebar() -> dict | None:
    health = cached_health()
    with st.sidebar:
        html(
            '<div class="brand"><div class="brand-logo">🛰️</div><div>'
            '<div class="brand-name">Atlas Agent</div><div class="brand-sub">Dockerized AI Agent</div></div></div>'
        )
        st.button("＋  New conversation", on_click=new_conversation, type="primary", width="stretch")

        html('<div class="side-label">Navigate</div>')
        st.radio("Navigate", PAGES, key="page", label_visibility="collapsed",
                 format_func=lambda p: {"Chat": "💬  Chat", "Documents": "📄  Documents",
                                        "Agent Status": "📊  Agent Status"}[p])

        html('<div class="side-label">Recent conversations</div>')
        if health is None:
            st.caption("History unavailable while the backend is offline.")
        else:
            try:
                conversations = api.list_conversations()
            except api.ApiError as exc:
                conversations = []
                st.caption(str(exc))
            if not conversations:
                st.caption("No conversations yet.")
            for conv in conversations[:15]:
                active = conv["id"] == st.session_state.conv_id
                title = conv["title"] if len(conv["title"]) <= 34 else conv["title"][:33] + "…"
                st.button(
                    f"{'▸ ' if active else ''}{title}", key=f"conv_{conv['id']}",
                    on_click=open_conversation, args=(conv["id"],), width="stretch",
                    help=f"{conv['message_count']} messages · updated {conv['updated_at'][:16].replace('T', ' ')} UTC",
                )

        html('<div class="side-label">System</div>')
        if health:
            mode = health["mode"]
            html(
                badge("Backend online", "ok", dot=True, pulse=True) + "&nbsp;"
                + badge("Mock mode" if mode == "mock" else "LLM mode", "warn" if mode == "mock" else "accent")
                + f'<div class="meta-line">v{escape(health["version"])} · database {escape(health["database"])}</div>'
            )
        else:
            html(badge("Backend offline", "err", dot=True)
                 + f'<div class="meta-line">{escape(api.BACKEND_URL)}</div>')
        st.write("")
        label = "☀️  Light mode" if st.session_state.theme == "dark" else "🌙  Dark mode"
        st.button(label, on_click=toggle_theme, width="stretch")
    return health
