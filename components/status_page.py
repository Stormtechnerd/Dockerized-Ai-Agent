"""Agent status page: backend health, mode, tool availability, limits and usage stats."""

from __future__ import annotations

from html import escape

import streamlit as st

from components import api_client as api
from components.widgets import TOOL_ICONS, badge, html, kv_rows, page_header


def render_status_page(health: dict | None) -> None:
    page_header("Agent Status", "Live configuration and health of the agent backend.")
    if st.button("↻  Refresh"):
        st.cache_data.clear()
        st.rerun()
    if health is None:
        st.error(f"Backend unreachable at `{api.BACKEND_URL}`.")
        return
    try:
        status = api.agent_status()
    except api.ApiError as exc:
        st.error(str(exc))
        return

    stats = status["stats"]
    tiles = [
        ("Backend", "Online" if health["status"] == "ok" else health["status"].title()),
        ("Conversations", f"{stats['conversations']:,}"),
        ("Messages", f"{stats['messages']:,}"),
        ("Documents", f"{stats['documents']:,}"),
    ]
    for col, (label, value) in zip(st.columns(4), tiles):
        with col:
            html(f'<div class="stat"><div class="stat-label">{label}</div><div class="stat-value">{escape(value)}</div></div>')
    st.write("")

    left, right = st.columns([1, 1], gap="large")
    with left:
        mode = status["mode"]
        rows = [
            ("Mode", badge("Mock (rule-based)", "warn") if mode == "mock" else badge("LLM tool-calling", "accent")),
            ("Model", f"<code>{escape(status['model'])}</code>"),
            ("Provider", escape(status["provider"])),
            ("API version", escape(health["version"])),
            ("Database", badge(health["database"], "ok" if health["database"] == "ok" else "err")),
        ]
        reason = f'<div class="meta-line">{escape(status["mode_reason"])}</div>' if status.get("mode_reason") else ""
        html(f'<div class="card"><div class="card-title">Runtime</div>{kv_rows(rows)}{reason}</div>')
    with right:
        limits = status["limits"]
        rows = [
            ("Max agent steps / request", str(limits["max_agent_steps"])),
            ("Max tool calls / request", str(limits["max_tool_calls"])),
            ("Memory window (messages)", str(limits["history_window"])),
            ("Upload limit", f"{limits['max_upload_mb']} MB"),
            ("LLM timeout", f"{limits['llm_timeout_seconds']:.0f}s"),
        ]
        html(f'<div class="card"><div class="card-title">Safeguards</div>{kv_rows(rows)}</div>')

    html('<div class="side-label">Tools</div>')
    cols = st.columns(3)
    for i, tool in enumerate(status["tools"]):
        with cols[i % 3]:
            state = badge("Available", "ok", dot=True) if tool["available"] else badge("Not configured", "warn", dot=True)
            html(
                f'<div class="tool-card" style="margin-bottom:.9rem"><div style="display:flex;justify-content:space-between;align-items:center">'
                f'<span style="font-size:1.4rem">{TOOL_ICONS.get(tool["name"], "🔧")}</span>{state}</div>'
                f'<h4>{escape(tool["label"])}</h4><p>{escape(tool["description"][:190])}…</p></div>'
            )
    with st.expander("Raw status JSON"):
        st.json(status)
