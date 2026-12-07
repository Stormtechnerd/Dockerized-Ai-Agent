"""Documents page: upload files to the active conversation and launch analyses."""

from __future__ import annotations

from html import escape

import streamlit as st

from components import api_client as api
from components.state import queue_prompt, show_flash
from components.widgets import html, page_header


def render_documents_page(health: dict | None) -> None:
    page_header("Documents", "Upload PDF or TXT files. Each conversation keeps its own private documents.")
    show_flash()
    if health is None:
        st.error("The backend is offline, so documents can't be uploaded right now.")
        return

    conv_id = st.session_state.conv_id
    left, right = st.columns([1.3, 1], gap="large")
    with left:
        html('<div class="card"><div class="card-title">Upload</div>'
             '<div class="tl-body">Max 10 MB · PDF with selectable text or UTF-8 TXT. '
             + ("Files attach to the <b>current conversation</b>." if conv_id
                else "A new conversation will be created for the upload.")
             + "</div></div>")
        uploaded = st.file_uploader("Choose a file", type=["pdf", "txt"],
                                    key=f"doc_uploader_{st.session_state.upload_nonce}")
        if uploaded is not None:
            with st.spinner(f"Processing {uploaded.name}…"):
                try:
                    result = api.upload_document(uploaded.name, uploaded.getvalue(), uploaded.type, conv_id)
                except api.ApiError as exc:
                    st.session_state.flash = ("error", f"Upload failed: {exc}")
                else:
                    st.session_state.conv_id = result["conversation_id"]
                    st.session_state.flash = ("success", f"Uploaded **{result['document']['filename']}**.")
            st.session_state.upload_nonce += 1
            st.rerun()

    with right:
        docs = []
        if conv_id:
            try:
                docs = api.get_conversation(conv_id)["documents"]
            except api.ApiError as exc:
                st.error(str(exc))
        rows = "".join(
            f'<div class="kv"><span>📄 {escape(d["filename"])}</span>'
            f'<span>{d["size_bytes"] / 1024:,.1f} KB · {d["char_count"]:,} chars</span></div>'
            for d in docs
        ) or '<div class="tl-body">No documents in this conversation yet.</div>'
        html(f'<div class="card"><div class="card-title">In this conversation</div>{rows}</div>')

        if docs:
            latest = docs[-1]["filename"]
            st.button(f"✨  Summarize {latest}", type="primary", width="stretch",
                      on_click=queue_prompt, args=(f"Summarize the document {latest}",))
            st.button("🔎  List the key facts and figures", width="stretch",
                      on_click=queue_prompt, args=("What are the key facts and figures in the document?",))
            question = st.text_input("Ask a question about your documents",
                                     placeholder="e.g. What does the document say about revenue?")
            st.button("Ask Atlas →", width="stretch", disabled=not question.strip(),
                      on_click=queue_prompt, args=(question.strip(),))
