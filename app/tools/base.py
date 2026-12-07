"""Shared tool primitives: context, result envelope and base class."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.config import Settings
    from app.database.db import Database


@dataclass
class ToolContext:
    """What a tool is allowed to see: only the current conversation."""

    conversation_id: str
    db: "Database"
    settings: "Settings"


@dataclass
class ToolResult:
    """Uniform result envelope. `status` is one of success | error | unavailable.

    'unavailable' means the capability could not run at all (e.g. missing API key)
    and must never be presented to the user as a successful result."""

    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    status: str = "success"

    @classmethod
    def success(cls, **data: Any) -> "ToolResult":
        return cls(ok=True, data=data, status="success")

    @classmethod
    def failure(cls, message: str) -> "ToolResult":
        return cls(ok=False, error=message, status="error")

    @classmethod
    def unavailable(cls, message: str) -> "ToolResult":
        return cls(ok=False, error=message, status="unavailable")

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"status": self.status, "ok": self.ok}
        if self.data:
            payload["data"] = self.data
        if self.error:
            payload["error"] = self.error
        return payload


class ToolInputError(ValueError):
    """Raised by a tool when its arguments are invalid; message is user-safe."""


class BaseTool:
    name: str = ""
    label: str = ""
    description: str = ""
    parameters: dict[str, Any] = {"type": "object", "properties": {}}

    def is_available(self, settings: "Settings") -> bool:  # noqa: ARG002
        return True

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:  # pragma: no cover
        raise NotImplementedError

    def spec(self) -> dict[str, Any]:
        """OpenAI function-calling schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def summarize(self, result: ToolResult) -> str:
        """One-line human summary for the activity panel."""
        if not result.ok:
            return result.error or "failed"
        return "completed"
