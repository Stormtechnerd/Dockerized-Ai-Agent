"""Pydantic request/response models for the public API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000, description="User instruction.")
    conversation_id: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{32}$", description="Continue an existing conversation."
    )

    @field_validator("message")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message must not be blank")
        return v.strip()


class TraceEvent(BaseModel):
    step: int
    tool: str
    label: str
    arguments: dict[str, Any]
    status: str
    summary: str
    duration_ms: int


class PlanStep(BaseModel):
    number: int
    title: str
    status: str


class Plan(BaseModel):
    conversation_id: str
    goal: str
    steps: list[PlanStep]
    created_at: str
    updated_at: str


class ChatResponse(BaseModel):
    conversation_id: str
    message_id: str
    reply: str
    trace: list[TraceEvent]
    plan: Plan | None
    mode: str
    model: str
    steps: int
    tool_calls: int
    stop_reason: str
    duration_ms: int


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class Message(BaseModel):
    id: str
    role: str
    content: str
    trace: list[TraceEvent] = []
    plan: Plan | None = None
    created_at: str


class DocumentInfo(BaseModel):
    id: str
    conversation_id: str
    filename: str
    file_type: str
    size_bytes: int
    char_count: int
    created_at: str


class ConversationDetail(ConversationSummary):
    messages: list[Message]
    documents: list[DocumentInfo]
    plan: Plan | None


class UploadResponse(BaseModel):
    conversation_id: str
    document: DocumentInfo
    preview: str


class ToolStatus(BaseModel):
    name: str
    label: str
    description: str
    available: bool


class AgentStatus(BaseModel):
    status: str
    mode: str
    mode_reason: str | None
    provider: str
    model: str
    tools: list[ToolStatus]
    limits: dict[str, int | float]
    stats: dict[str, int]


class HealthResponse(BaseModel):
    status: str
    version: str
    mode: str
    database: str
