"""Small HTML render helpers. Every dynamic value is HTML-escaped."""

from __future__ import annotations

import json
from html import escape
from typing import Any

import streamlit as st

TOOL_ICONS = {
    "calculator": "🧮", "web_search": "🌐", "document_reader": "📄",
    "task_planner": "🗂️", "datetime": "📅",
}
STEP_ICON = {"completed": "✓", "in_progress": "•", "pending": ""}


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def badge(text: str, kind: str = "", dot: bool = False, pulse: bool = False) -> str:
    dot_html = f'<span class="dot{" pulse" if pulse else ""}"></span>' if dot else ""
    return f'<span class="badge {kind}">{dot_html}{escape(text)}</span>'


def page_header(title: str, subtitle: str, right_html: str = "") -> None:
    html(
        f'<div class="page-head"><div><div class="page-title">{escape(title)}</div>'
        f'<div class="page-sub">{escape(subtitle)}</div></div><div>{right_html}</div></div>'
    )


def tool_chips(trace: list[dict[str, Any]]) -> str:
    if not trace:
        return ""
    chips = "".join(
        f'<span class="chip {escape(t["status"]) if t["status"] != "success" else ""}">'
        f'{TOOL_ICONS.get(t["tool"], "🔧")} {escape(t.get("label") or t["tool"])}'
        f'{" · unavailable" if t["status"] == "unavailable" else " · failed" if t["status"] == "error" else ""}</span>'
        for t in trace
    )
    return f'<div class="tool-chips">{chips}</div>'


def render_trace_details(trace: list[dict[str, Any]]) -> None:
    if not trace:
        return
    with st.expander(f"Execution trace · {len(trace)} tool call{'s' if len(trace) != 1 else ''}"):
        for t in trace:
            st.markdown(
                f"**Step {t['step']} · {TOOL_ICONS.get(t['tool'], '🔧')} {t.get('label') or t['tool']}** "
                f"— `{t['status']}` · {t['duration_ms']} ms  \n{t['summary']}"
            )
            st.code(json.dumps(t.get("arguments", {}), indent=2), language="json")


def timeline(trace: list[dict[str, Any]]) -> str:
    if not trace:
        return '<div class="tl-body">No tools were needed for the last answer.</div>'
    items = "".join(
        f'<div class="tl-item {escape(t["status"])}"><div class="tl-head">'
        f'<span>{TOOL_ICONS.get(t["tool"], "🔧")} {escape(t.get("label") or t["tool"])}</span>'
        f'<span class="tl-time">step {t["step"]} · {t["duration_ms"]} ms</span></div>'
        f'<div class="tl-body">{escape(t["summary"])}</div></div>'
        for t in trace
    )
    return f'<div class="timeline">{items}</div>'


def plan_card(plan: dict[str, Any] | None) -> str:
    if not plan:
        return (
            '<div class="card"><div class="card-title">Execution plan</div>'
            '<div class="tl-body">No plan yet. Ask for a step-by-step plan to see it tracked here.</div></div>'
        )
    steps = plan["steps"]
    done = sum(1 for s in steps if s["status"] == "completed")
    pct = int(done / len(steps) * 100) if steps else 0
    rows = "".join(
        f'<div class="step {escape(s["status"])}"><div class="step-ico">'
        f'{STEP_ICON[s["status"]] or s["number"]}</div><div class="step-title">{escape(s["title"])}</div></div>'
        for s in steps
    )
    return (
        f'<div class="card"><div class="card-title"><span>Execution plan</span>'
        f'<span class="badge accent">{done}/{len(steps)} done</span></div>'
        f'<div class="plan-goal">{escape(plan["goal"][:160])}</div>'
        f'<div class="progress"><div style="width:{pct}%"></div></div>{rows}</div>'
    )


def thinking(message: str = "Agent is working", sub: str = "Understanding the request · selecting tools · executing") -> str:
    return (
        f'<div class="thinking"><div class="orbit"></div><div>'
        f'<div class="thinking-text shimmer">{escape(message)}…</div>'
        f'<div class="thinking-sub">{escape(sub)}</div></div></div>'
    )


def kv_rows(rows: list[tuple[str, str]]) -> str:
    return "".join(f'<div class="kv"><span>{escape(k)}</span><span>{v}</span></div>' for k, v in rows)
