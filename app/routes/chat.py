"""Chat, conversation history and agent status endpoints."""

from __future__ import annotations

import logging
import shutil

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.agent.llm import LLMError
from app.schemas import (
    AgentStatus,
    ChatRequest,
    ChatResponse,
    ConversationDetail,
    ConversationSummary,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["agent"])

ID_PATTERN = r"^[a-f0-9]{32}$"


@router.post("/chat", response_model=ChatResponse)
async def chat(payload: ChatRequest, request: Request):
    state = request.app.state
    settings = state.settings
    if len(payload.message) > settings.max_message_chars:
        raise HTTPException(422, "Message is too long.")

    db = state.db
    if payload.conversation_id:
        if not db.get_conversation(payload.conversation_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
        conversation_id = payload.conversation_id
    else:
        conversation_id = db.create_conversation()["id"]

    agent = state.agent
    # History is loaded before the new message is stored, so it isn't duplicated in context.
    try:
        run = await run_in_threadpool(agent.run, conversation_id, payload.message)
    except LLMError as exc:
        agent.memory.save_user_message(conversation_id, payload.message)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    agent.memory.save_user_message(conversation_id, payload.message)
    saved = agent.memory.save_assistant_message(conversation_id, run.reply, run.trace, run.plan)
    return ChatResponse(
        conversation_id=conversation_id,
        message_id=saved["id"],
        reply=run.reply,
        trace=run.trace,
        plan=run.plan,
        mode=agent.mode,
        model=getattr(agent.llm, "name", "unknown"),
        steps=run.steps,
        tool_calls=run.tool_calls,
        stop_reason=run.stop_reason,
        duration_ms=run.duration_ms,
    )


@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(request: Request, limit: int = 100):
    limit = max(1, min(limit, 500))
    return request.app.state.db.list_conversations(limit)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: str, request: Request):
    db = request.app.state.db
    conv = db.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    messages = db.get_messages(conversation_id)
    return {
        **conv,
        "message_count": len(messages),
        "messages": messages,
        "documents": db.list_documents(conversation_id),
        "plan": db.get_plan(conversation_id),
    }


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: str, request: Request):
    state = request.app.state
    if not state.db.delete_conversation(conversation_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found.")
    upload_dir = state.settings.upload_dir / conversation_id
    if conversation_id.isalnum() and upload_dir.is_dir():
        shutil.rmtree(upload_dir, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/agent/status", response_model=AgentStatus)
def agent_status(request: Request):
    state = request.app.state
    settings = state.settings
    agent = state.agent
    return AgentStatus(
        status="ready",
        mode=agent.mode,
        mode_reason=settings.mock_reason,
        provider="mock" if agent.mode == "mock" else (settings.openai_base_url or "https://api.openai.com/v1"),
        model=getattr(agent.llm, "name", "unknown"),
        tools=[
            {"name": t.name, "label": t.label, "description": t.description,
             "available": t.is_available(settings)}
            for t in agent.tools.values()
        ],
        limits={
            "max_agent_steps": settings.max_agent_steps,
            "max_tool_calls": settings.max_tool_calls,
            "history_window": settings.history_window,
            "max_upload_mb": settings.max_upload_mb,
            "llm_timeout_seconds": settings.llm_timeout_seconds,
        },
        stats=state.db.stats(),
    )
