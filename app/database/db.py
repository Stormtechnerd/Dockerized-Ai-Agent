"""SQLite persistence for conversations, messages, documents and task plans."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    trace           TEXT,
    plan            TEXT,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE TABLE IF NOT EXISTS documents (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    filename        TEXT NOT NULL,
    file_type       TEXT NOT NULL,
    stored_path     TEXT NOT NULL,
    size_bytes      INTEGER NOT NULL,
    char_count      INTEGER NOT NULL,
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_conv ON documents(conversation_id, created_at);
CREATE TABLE IF NOT EXISTS plans (
    conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
    goal            TEXT NOT NULL,
    steps           TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


class Database:
    """Thin repository over SQLite. A new connection is opened per operation,
    which keeps it safe to use from FastAPI's thread pool."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    # -- connection handling ------------------------------------------------------
    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)

    def ping(self) -> bool:
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    # -- conversations ---------------------------------------------------------------
    def create_conversation(self, title: str = "New conversation") -> dict[str, Any]:
        now = utcnow()
        conv = {"id": new_id(), "title": title[:120], "created_at": now, "updated_at": now}
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (conv["id"], conv["title"], now, now),
            )
        return conv

    def get_conversation(self, conversation_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_conversations(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)
                          AS message_count
                   FROM conversations c ORDER BY c.updated_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_conversation(self, conversation_id: str, title: str | None = None) -> None:
        with self.connect() as conn:
            if title is not None:
                conn.execute(
                    "UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                    (title[:120], utcnow(), conversation_id),
                )
            else:
                conn.execute(
                    "UPDATE conversations SET updated_at = ? WHERE id = ?",
                    (utcnow(), conversation_id),
                )

    def delete_conversation(self, conversation_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        return cur.rowcount > 0

    # -- messages ----------------------------------------------------------------------
    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        trace: list[dict[str, Any]] | None = None,
        plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        msg = {
            "id": new_id(),
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "trace": trace or [],
            "plan": plan,
            "created_at": utcnow(),
        }
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO messages (id, conversation_id, role, content, trace, plan, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    msg["id"],
                    conversation_id,
                    role,
                    content,
                    json.dumps(msg["trace"]),
                    json.dumps(plan) if plan else None,
                    msg["created_at"],
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (msg["created_at"], conversation_id),
            )
        return msg

    def get_messages(self, conversation_id: str, limit: int | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if limit:
                rows = conn.execute(
                    """SELECT * FROM (SELECT *, rowid AS seq FROM messages WHERE conversation_id = ?
                       ORDER BY created_at DESC, rowid DESC LIMIT ?) ORDER BY created_at, seq""",
                    (conversation_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at, rowid",
                    (conversation_id,),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d.pop("seq", None)
            d["trace"] = json.loads(d["trace"]) if d["trace"] else []
            d["plan"] = json.loads(d["plan"]) if d["plan"] else None
            out.append(d)
        return out

    # -- documents -----------------------------------------------------------------------
    def add_document(
        self,
        conversation_id: str,
        document_id: str,
        filename: str,
        file_type: str,
        stored_path: str,
        size_bytes: int,
        text: str,
    ) -> dict[str, Any]:
        doc = {
            "id": document_id,
            "conversation_id": conversation_id,
            "filename": filename,
            "file_type": file_type,
            "stored_path": stored_path,
            "size_bytes": size_bytes,
            "char_count": len(text),
            "created_at": utcnow(),
        }
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO documents (id, conversation_id, filename, file_type, stored_path,
                                          size_bytes, char_count, text, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    doc["id"], conversation_id, filename, file_type, stored_path,
                    size_bytes, doc["char_count"], text, doc["created_at"],
                ),
            )
        return doc

    def list_documents(self, conversation_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT id, conversation_id, filename, file_type, stored_path, size_bytes,
                          char_count, created_at
                   FROM documents WHERE conversation_id = ? ORDER BY created_at, rowid""",
                (conversation_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_document(self, conversation_id: str, document_id: str) -> dict[str, Any] | None:
        """Fetch a document, scoped to its conversation (session isolation)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE id = ? AND conversation_id = ?",
                (document_id, conversation_id),
            ).fetchone()
        return dict(row) if row else None

    # -- plans ------------------------------------------------------------------------------
    def get_plan(self, conversation_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM plans WHERE conversation_id = ?", (conversation_id,)
            ).fetchone()
        if not row:
            return None
        plan = dict(row)
        plan["steps"] = json.loads(plan["steps"])
        return plan

    def save_plan(self, conversation_id: str, goal: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
        now = utcnow()
        existing = self.get_plan(conversation_id)
        created = existing["created_at"] if existing and existing["goal"] == goal else now
        with self.connect() as conn:
            conn.execute(
                """INSERT INTO plans (conversation_id, goal, steps, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(conversation_id) DO UPDATE SET
                       goal = excluded.goal, steps = excluded.steps,
                       created_at = excluded.created_at, updated_at = excluded.updated_at""",
                (conversation_id, goal, json.dumps(steps), created, now),
            )
        return self.get_plan(conversation_id)  # type: ignore[return-value]

    # -- stats ---------------------------------------------------------------------------------
    def stats(self) -> dict[str, int]:
        with self.connect() as conn:
            return {
                "conversations": conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
                "messages": conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0],
                "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            }
