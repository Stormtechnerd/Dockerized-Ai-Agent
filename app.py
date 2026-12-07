"""Atlas — Streamlit dashboard for the Dockerized AI Agent."""

from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="Atlas · Dockerized AI Agent",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="expanded",
)

from components.chat_page import render_chat_page  # noqa: E402
from components.documents_page import render_documents_page  # noqa: E402
from components.sidebar import render_sidebar  # noqa: E402
from components.state import init_state  # noqa: E402
from components.status_page import render_status_page  # noqa: E402
from components.theme import apply_theme  # noqa: E402

init_state()
apply_theme(st.session_state.theme)
health = render_sidebar()

page = st.session_state.page
if page == "Documents":
    render_documents_page(health)
elif page == "Agent Status":
    render_status_page(health)
else:
    render_chat_page(health)
