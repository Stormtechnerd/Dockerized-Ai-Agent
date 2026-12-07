"""Session-state helpers and callbacks shared by all pages."""

from __future__ import annotations

import streamlit as st

from components import api_client as api

PAGES = ["Chat", "Documents", "Agent Status"]


def init_state() -> None:
    defaults = {
        "conv_id": None,
        "theme": "dark",
        "page": "Chat",
        "pending_prompt": None,
        "upload_nonce": 0,
        "flash": None,
        "last_meta": None,
    }
    first_run = "conv_id" not in st.session_state
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)
    if first_run:  # deep links: ?c=<conversation_id>&page=documents|status&theme=light
        params = st.query_params
        conv = params.get("c", "")
        if len(conv) == 32 and conv.isalnum():
            st.session_state.conv_id = conv
        page = {"chat": "Chat", "documents": "Documents", "status": "Agent Status"}.get(params.get("page", "").lower())
        if page:
            st.session_state.page = page
        if params.get("theme") in {"light", "dark"}:
            st.session_state.theme = params["theme"]


def new_conversation() -> None:
    st.session_state.conv_id = None
    st.session_state.last_meta = None
    st.session_state.page = "Chat"


def open_conversation(conv_id: str) -> None:
    st.session_state.conv_id = conv_id
    st.session_state.last_meta = None
    st.session_state.page = "Chat"


def queue_prompt(prompt: str) -> None:
    st.session_state.pending_prompt = prompt
    st.session_state.page = "Chat"


def clear_chat() -> None:
    conv_id = st.session_state.conv_id
    if conv_id:
        try:
            api.delete_conversation(conv_id)
            st.session_state.flash = ("success", "Conversation deleted.")
        except api.ApiError as exc:
            st.session_state.flash = ("error", str(exc))
    new_conversation()


def toggle_theme() -> None:
    st.session_state.theme = "light" if st.session_state.theme == "dark" else "dark"


def show_flash() -> None:
    flash = st.session_state.flash
    if flash:
        kind, message = flash
        {"success": st.success, "error": st.error, "info": st.info}.get(kind, st.info)(message)
        st.session_state.flash = None
