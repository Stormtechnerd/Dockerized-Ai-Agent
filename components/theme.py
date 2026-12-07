"""Theme injection: CSS variables per mode + the shared stylesheet."""

from __future__ import annotations

from pathlib import Path

import streamlit as st

STYLES = Path(__file__).resolve().parent.parent / "styles" / "app.css"

PALETTES = {
    "dark": {
        "--bg": "#0b0f17", "--bg-elev": "#111827", "--panel": "#141c2b", "--panel-2": "#1a2335",
        "--border": "#243049", "--text": "#e6eaf2", "--muted": "#8b97ad", "--accent": "#7c6cff",
        "--accent-2": "#22d3ee", "--accent-soft": "rgba(124,108,255,.14)", "--success": "#34d399",
        "--warning": "#fbbf24", "--danger": "#f87171", "--shadow": "0 8px 30px rgba(0,0,0,.35)",
        "--user-bubble": "linear-gradient(135deg,#6d5dfc 0%,#8b5cf6 100%)", "--user-text": "#ffffff",
        "--code-bg": "#0d1320",
    },
    "light": {
        "--bg": "#f5f7fb", "--bg-elev": "#ffffff", "--panel": "#ffffff", "--panel-2": "#f1f4fa",
        "--border": "#e2e8f0", "--text": "#0f172a", "--muted": "#64748b", "--accent": "#5b4cf0",
        "--accent-2": "#0891b2", "--accent-soft": "rgba(91,76,240,.10)", "--success": "#059669",
        "--warning": "#d97706", "--danger": "#dc2626", "--shadow": "0 8px 24px rgba(15,23,42,.08)",
        "--user-bubble": "linear-gradient(135deg,#5b4cf0 0%,#7c3aed 100%)", "--user-text": "#ffffff",
        "--code-bg": "#f1f5f9",
    },
}


def apply_theme(mode: str) -> None:
    palette = PALETTES.get(mode, PALETTES["dark"])
    variables = ";".join(f"{k}:{v}" for k, v in palette.items())
    css = STYLES.read_text(encoding="utf-8")
    st.markdown(
        f"<style>:root{{{variables};color-scheme:{mode};}}\n{css}</style>",
        unsafe_allow_html=True,
    )
