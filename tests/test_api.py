from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_pdf


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "1.0.0", "mode": "mock", "database": "ok"}


def test_agent_status(client):
    body = client.get("/api/agent/status").json()
    assert body["mode"] == "mock" and body["mode_reason"]
    tools = {t["name"]: t["available"] for t in body["tools"]}
    assert tools == {"calculator": True, "web_search": False, "document_reader": True,
                     "task_planner": True, "datetime": True}
    assert body["limits"]["max_agent_steps"] == 6


def test_chat_creates_conversation_and_persists(client):
    r = client.post("/api/chat", json={"message": "What is 7 * 8?"})
    assert r.status_code == 200
    body = r.json()
    assert "**56**" in body["reply"] and body["trace"][0]["tool"] == "calculator"
    conv_id = body["conversation_id"]

    r2 = client.post("/api/chat", json={"message": "Create a plan to write a report, then review it", "conversation_id": conv_id})
    assert r2.status_code == 200 and r2.json()["plan"]["steps"][0]["title"] == "Write a report"

    convs = client.get("/api/conversations").json()
    assert convs[0]["id"] == conv_id and convs[0]["message_count"] == 4
    assert convs[0]["title"] == "What is 7 * 8?"

    detail = client.get(f"/api/conversations/{conv_id}").json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][1]["trace"][0]["summary"] == "7 * 8 = 56"
    assert detail["plan"]["goal"]


def test_chat_validation(client):
    assert client.post("/api/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/chat", json={}).status_code == 422
    assert client.post("/api/chat", json={"message": "x" * 9000}).status_code == 422
    assert client.post("/api/chat", json={"message": "hi", "conversation_id": "../etc"}).status_code == 422
    assert client.post("/api/chat", json={"message": "hi", "conversation_id": "0" * 32}).status_code == 404


def test_conversation_not_found_and_delete(client):
    assert client.get("/api/conversations/" + "0" * 32).status_code == 404
    assert client.delete("/api/conversations/" + "0" * 32).status_code == 404
    conv_id = client.post("/api/chat", json={"message": "hello"}).json()["conversation_id"]
    assert client.delete(f"/api/conversations/{conv_id}").status_code == 204
    assert client.get(f"/api/conversations/{conv_id}").status_code == 404


def test_document_upload_and_analysis(client, settings):
    pdf = make_pdf([
        "Project Atlas Quarterly Report.",
        "Revenue grew by 18 percent in the third quarter.",
        "The team shipped the containerized agent platform to production.",
    ])
    r = client.post("/api/documents/upload", files={"file": ("report.pdf", pdf, "application/pdf")})
    assert r.status_code == 201, r.text
    body = r.json()
    conv_id = body["conversation_id"]
    assert body["document"]["file_type"] == "pdf" and "Revenue grew" in body["preview"]
    assert (settings.upload_dir / conv_id).is_dir()

    listed = client.get("/api/documents", params={"conversation_id": conv_id}).json()
    assert listed[0]["filename"] == "report.pdf"

    chat = client.post("/api/chat", json={"message": "What does the document say about revenue?", "conversation_id": conv_id}).json()
    assert chat["trace"][0]["tool"] == "document_reader" and "18 percent" in chat["reply"]

    summary = client.post("/api/chat", json={"message": "Summarize the document", "conversation_id": conv_id}).json()
    assert summary["trace"][0]["status"] == "success" and "report.pdf" in summary["reply"]

    # deleting the conversation removes its files too
    client.delete(f"/api/conversations/{conv_id}")
    assert not (settings.upload_dir / conv_id).exists()


def test_document_upload_validation(client):
    bad_type = client.post("/api/documents/upload", files={"file": ("x.exe", b"MZ", "application/octet-stream")})
    assert bad_type.status_code == 415
    too_big = client.post("/api/documents/upload", files={"file": ("big.txt", b"a" * (1024 * 1024 + 10), "text/plain")})
    assert too_big.status_code == 413
    fake_pdf = client.post("/api/documents/upload", files={"file": ("fake.pdf", b"hello", "application/pdf")})
    assert fake_pdf.status_code == 422
    empty = client.post("/api/documents/upload", files={"file": ("empty.txt", b"", "text/plain")})
    assert empty.status_code == 422
    unknown_conv = client.post("/api/documents/upload", files={"file": ("a.txt", b"hello world", "text/plain")},
                               data={"conversation_id": "0" * 32})
    assert unknown_conv.status_code == 404


def test_documents_isolated_between_conversations(client):
    a = client.post("/api/documents/upload", files={"file": ("a.txt", b"Alpha project budget is 500 dollars.", "text/plain")}).json()
    b_conv = client.post("/api/chat", json={"message": "hello"}).json()["conversation_id"]
    reply = client.post("/api/chat", json={"message": "What does the document say about the budget?", "conversation_id": b_conv}).json()
    assert reply["trace"][0]["status"] == "error" and "500 dollars" not in reply["reply"]
    assert a["conversation_id"] != b_conv


def test_data_persists_across_app_restart(settings):
    with TestClient(create_app(settings)) as c1:
        conv_id = c1.post("/api/chat", json={"message": "Remember: 2 + 2"}).json()["conversation_id"]
    with TestClient(create_app(settings)) as c2:  # fresh app, same storage volume
        detail = c2.get(f"/api/conversations/{conv_id}")
        assert detail.status_code == 200 and len(detail.json()["messages"]) == 2


def test_internal_errors_are_not_leaked(client, monkeypatch):
    def explode(*args, **kwargs):
        raise RuntimeError("secret internal detail sk-123")

    monkeypatch.setattr(client.app.state.db, "list_conversations", explode)
    c = TestClient(client.app, raise_server_exceptions=False)
    r = c.get("/api/conversations")
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error."}
