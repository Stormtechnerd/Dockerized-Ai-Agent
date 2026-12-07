"""Conversation memory backed by SQLite."""

from __future__ import annotations

from typing import Any

from app.database.db import Database


class ConversationMemory:
    def __init__(self, db: Database, window: int = 20) -> None:
        self.db = db
        self.window = window

    def load_context(self, conversation_id: str) -> list[dict[str, Any]]:
        """Recent user/assistant turns as chat messages (tool internals are not replayed)."""
        history = self.db.get_messages(conversation_id, limit=self.window)
        return [{"role": m["role"], "content": m["content"]} for m in history]

    def save_user_message(self, conversation_id: str, content: str) -> dict[str, Any]:
        conv = self.db.get_conversation(conversation_id)
        if conv and conv["title"] == "New conversation":
            title = " ".join(content.split())
            self.db.update_conversation(conversation_id, title=title[:60] + ("…" if len(title) > 60 else ""))
        return self.db.add_message(conversation_id, "user", content)

    def save_assistant_message(
        self,
        conversation_id: str,
        content: str,
        trace: list[dict[str, Any]],
        plan: dict[str, Any] | None,
    ) -> dict[str, Any]:
        return self.db.add_message(conversation_id, "assistant", content, trace=trace, plan=plan)
