#!/usr/bin/env python3
"""End-to-end smoke test against a running stack (local or Docker). Standard library only.

Usage:
  python scripts/smoke_test.py                       # full check, writes state file
  python scripts/smoke_test.py --verify-persistence  # after a restart: data must still exist
Environment: BACKEND_URL (default http://localhost:8000), FRONTEND_URL (default http://localhost:8501)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BACKEND = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
FRONTEND = os.getenv("FRONTEND_URL", "http://localhost:8501").rstrip("/")
STATE_FILE = Path(os.getenv("SMOKE_STATE_FILE", Path(__file__).with_name(".smoke_state.json")))


def request(method: str, url: str, body: bytes | None = None, headers: dict | None = None, timeout: int = 60):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if raw and resp.headers.get_content_type() == "application/json" else raw)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def post_json(path: str, payload: dict):
    return request("POST", BACKEND + path, json.dumps(payload).encode(), {"Content-Type": "application/json"})


def upload(path: str, filename: str, content: bytes, fields: dict):
    boundary = uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: text/plain\r\n\r\n".encode() + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return request("POST", BACKEND + path, b"".join(parts), {"Content-Type": f"multipart/form-data; boundary={boundary}"})


def check(label: str, condition: bool, detail: object = "") -> None:
    print(f"  {'PASS' if condition else 'FAIL'}  {label}")
    if not condition:
        print(f"        -> {str(detail)[:400]}")
        sys.exit(1)


def wait_for(url: str, seconds: int = 90) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            status, _ = request("GET", url, timeout=5)
            if status == 200:
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(2)
    check(f"{url} becomes ready", False, "timed out")


def full_check() -> None:
    print(f"Smoke test -> backend {BACKEND}, frontend {FRONTEND}")
    wait_for(BACKEND + "/health")
    status, health = request("GET", BACKEND + "/health")
    check("GET /health returns ok", status == 200 and health["status"] == "ok", health)

    status, agent = request("GET", BACKEND + "/api/agent/status")
    check("GET /api/agent/status lists 5 tools", status == 200 and len(agent["tools"]) == 5, agent)

    status, r = post_json("/api/chat", {"message": "What is (1250 * 18%) + sqrt(144)?"})
    check("calculator tool via /api/chat", status == 200 and any(t["tool"] == "calculator" and t["status"] == "success" for t in r["trace"]), r)
    if agent["mode"] == "mock":
        check("calculator result is 237", "237" in r["reply"], r["reply"])
    conv = r["conversation_id"]

    status, r = post_json("/api/chat", {"message": "Create a plan to research Docker, then write a Dockerfile, then deploy it", "conversation_id": conv})
    check("task planner creates a plan", status == 200 and r["plan"] and len(r["plan"]["steps"]) >= 3, r)

    status, r = upload("/api/documents/upload", "notes.txt",
                       b"Atlas release notes. The container image size dropped to 180 MB after the multi-stage build.",
                       {"conversation_id": conv})
    check("document upload", status == 201, r)
    status, r = post_json("/api/chat", {"message": "What does the document say about the image size?", "conversation_id": conv})
    check("document analysis via agent", status == 200 and any(t["tool"] == "document_reader" for t in r["trace"]), r)

    status, r = post_json("/api/chat", {"message": "", "conversation_id": conv})
    check("validation rejects empty message (422)", status == 422, status)

    status, detail = request("GET", f"{BACKEND}/api/conversations/{conv}")
    check("conversation history stored", status == 200 and len(detail["messages"]) == 6, detail)

    wait_for(FRONTEND + "/_stcore/health")
    status, body = request("GET", FRONTEND + "/_stcore/health")
    check("frontend health endpoint", status == 200, body)

    STATE_FILE.write_text(json.dumps({"conversation_id": conv, "messages": len(detail["messages"])}))
    print("All smoke checks passed.")


def verify_persistence() -> None:
    state = json.loads(STATE_FILE.read_text())
    print(f"Persistence check for conversation {state['conversation_id']}")
    wait_for(BACKEND + "/health")
    status, detail = request("GET", f"{BACKEND}/api/conversations/{state['conversation_id']}")
    check("conversation survived restart", status == 200, status)
    check("all messages survived restart", len(detail["messages"]) == state["messages"], detail)
    check("uploaded document survived restart", len(detail["documents"]) == 1, detail["documents"])
    check("plan survived restart", detail["plan"] is not None, detail)
    print("Persistence verified.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-persistence", action="store_true")
    args = parser.parse_args()
    verify_persistence() if args.verify_persistence else full_check()
