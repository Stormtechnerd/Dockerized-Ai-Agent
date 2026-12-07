"""HTTP client for the backend API. All network errors become ApiError with a readable message."""

from __future__ import annotations

import os
from typing import Any

import requests

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
CHAT_TIMEOUT = float(os.getenv("CHAT_TIMEOUT_SECONDS", "180"))
DEFAULT_TIMEOUT = 10


class ApiError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _request(method: str, path: str, timeout: float = DEFAULT_TIMEOUT, **kwargs: Any) -> Any:
    url = f"{BACKEND_URL}{path}"
    try:
        response = requests.request(method, url, timeout=timeout, **kwargs)
    except requests.Timeout as exc:
        raise ApiError("The backend took too long to respond.") from exc
    except requests.ConnectionError as exc:
        raise ApiError(f"Cannot reach the backend at {BACKEND_URL}.") from exc
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        if isinstance(detail, list):  # FastAPI validation errors
            detail = "; ".join(str(d.get("msg", d)) for d in detail)
        raise ApiError(detail or f"Request failed (HTTP {response.status_code}).", response.status_code)
    if response.status_code == 204 or not response.content:
        return None
    return response.json()


def health() -> dict[str, Any]:
    return _request("GET", "/health", timeout=4)


def agent_status() -> dict[str, Any]:
    return _request("GET", "/api/agent/status")


def chat(message: str, conversation_id: str | None) -> dict[str, Any]:
    payload: dict[str, Any] = {"message": message}
    if conversation_id:
        payload["conversation_id"] = conversation_id
    return _request("POST", "/api/chat", json=payload, timeout=CHAT_TIMEOUT)


def list_conversations() -> list[dict[str, Any]]:
    return _request("GET", "/api/conversations", params={"limit": 50})


def get_conversation(conversation_id: str) -> dict[str, Any]:
    return _request("GET", f"/api/conversations/{conversation_id}")


def delete_conversation(conversation_id: str) -> None:
    _request("DELETE", f"/api/conversations/{conversation_id}")


def upload_document(filename: str, data: bytes, mime: str, conversation_id: str | None) -> dict[str, Any]:
    form = {"conversation_id": conversation_id} if conversation_id else {}
    return _request(
        "POST", "/api/documents/upload", timeout=120,
        files={"file": (filename, data, mime or "application/octet-stream")}, data=form,
    )
