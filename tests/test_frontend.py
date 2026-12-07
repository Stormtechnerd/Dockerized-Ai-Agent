"""UI smoke tests using Streamlit's AppTest with the API client patched."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from components import api_client  # noqa: E402

APP = str(ROOT / "app.py")
HEALTH = {"status": "ok", "version": "1.0.0", "mode": "mock", "database": "ok"}
CONV_ID = "a" * 32


class FakeBackend:
    def __init__(self):
        self.messages = []
        self.sent = []

    def chat(self, message, conversation_id):
        self.sent.append((message, conversation_id))
        trace = [{"step": 1, "tool": "calculator", "label": "Calculator", "arguments": {"expression": "6*7"},
                  "status": "success", "summary": "6*7 = 42", "duration_ms": 1}]
        self.messages += [
            {"id": "u1", "role": "user", "content": message, "trace": [], "plan": None, "created_at": "2026-12-07T10:00:00"},
            {"id": "a1", "role": "assistant", "content": "The result is **42**.", "trace": trace, "plan": None,
             "created_at": "2026-12-07T10:00:01"},
        ]
        return {"conversation_id": CONV_ID, "message_id": "a1", "reply": "The result is **42**.", "trace": trace,
                "plan": None, "mode": "mock", "model": "mock-rules-v1", "steps": 2, "tool_calls": 1,
                "stop_reason": "completed", "duration_ms": 12}

    def get_conversation(self, conv_id):
        return {"id": CONV_ID, "title": "What is 6*7?", "created_at": "", "updated_at": "", "message_count": len(self.messages),
                "messages": self.messages, "documents": [], "plan": {
                    "conversation_id": CONV_ID, "goal": "Ship it", "created_at": "", "updated_at": "",
                    "steps": [{"number": 1, "title": "Build", "status": "completed"},
                              {"number": 2, "title": "Test", "status": "pending"}]}}

    def list_conversations(self):
        return [{"id": CONV_ID, "title": "What is 6*7?", "created_at": "", "updated_at": "2026-12-07T10:00:01",
                 "message_count": len(self.messages)}] if self.messages else []


@pytest.fixture(autouse=True)
def _fresh_cache():
    import streamlit as st

    st.cache_data.clear()
    yield
    st.cache_data.clear()


@pytest.fixture
def backend(monkeypatch):
    fake = FakeBackend()
    monkeypatch.setattr(api_client, "health", lambda: HEALTH)
    monkeypatch.setattr(api_client, "chat", fake.chat)
    monkeypatch.setattr(api_client, "get_conversation", fake.get_conversation)
    monkeypatch.setattr(api_client, "list_conversations", fake.list_conversations)
    monkeypatch.setattr(api_client, "agent_status", lambda: {
        "status": "ready", "mode": "mock", "mode_reason": "No key", "provider": "mock", "model": "mock-rules-v1",
        "tools": [{"name": "calculator", "label": "Calculator", "description": "Math", "available": True}],
        "limits": {"max_agent_steps": 6, "max_tool_calls": 10, "history_window": 20, "max_upload_mb": 10,
                   "llm_timeout_seconds": 60},
        "stats": {"conversations": 1, "messages": 2, "documents": 0}})
    return fake


def _run(at: AppTest) -> AppTest:
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at


def test_renders_offline_without_crashing(monkeypatch):
    def offline():
        raise api_client.ApiError("Cannot reach the backend")

    monkeypatch.setattr(api_client, "health", offline)
    at = _run(AppTest.from_file(APP))
    assert any("unreachable" in e.value for e in at.error)


def test_chat_round_trip(backend):
    at = _run(AppTest.from_file(APP))
    assert at.chat_input[0].disabled is False
    at.chat_input[0].set_value("What is 6*7?").run(timeout=30)
    assert not at.exception
    assert backend.sent == [("What is 6*7?", None)]
    assert at.session_state.conv_id == CONV_ID
    rendered = " ".join(m.value for m in at.markdown)
    assert "The result is **42**." in rendered and "Calculator" in rendered and "Build" in rendered


def test_suggestion_button_sends_prompt(backend):
    at = _run(AppTest.from_file(APP))
    next(b for b in at.button if b.key == "sugg_Calculate").click().run(timeout=30)
    assert backend.sent and backend.sent[0][0].startswith("What is (1250")


@pytest.mark.parametrize("page", ["Documents", "Agent Status"])
def test_other_pages_render(backend, page):
    at = _run(AppTest.from_file(APP))
    at.radio(key="page").set_value(page).run(timeout=30)
    assert not at.exception


def test_theme_toggle(backend):
    at = _run(AppTest.from_file(APP))
    next(b for b in at.button if "Light mode" in b.label).click().run(timeout=30)
    assert at.session_state.theme == "light"
