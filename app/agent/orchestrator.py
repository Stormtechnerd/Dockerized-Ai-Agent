"""Agent orchestrator: a bounded reason → act → observe loop over whitelisted tools.

Workflow per request:
  1. load memory + build system context      5. feed results back to the model
  2. model decides which tools to call        6. repeat until a final answer or limits hit
  3. arguments validated against the registry 7. return answer + execution trace + plan
  4. tools executed (timed, sandboxed errors)
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.agent.llm import ChatModel, LLMResponse, OpenAIChatModel, ToolCall
from app.agent.memory import ConversationMemory
from app.agent.mock_llm import MockChatModel
from app.agent.prompts import FINALIZE_INSTRUCTION, NO_DOCUMENTS, SYSTEM_PROMPT
from app.config import Settings
from app.database.db import Database
from app.tools import BaseTool, ToolContext, ToolResult, build_registry

logger = logging.getLogger(__name__)

MAX_TOOL_OUTPUT_CHARS = 12000
MAX_IDENTICAL_CALLS = 2


@dataclass
class AgentRun:
    reply: str
    trace: list[dict[str, Any]] = field(default_factory=list)
    plan: dict[str, Any] | None = None
    steps: int = 0
    tool_calls: int = 0
    stop_reason: str = "completed"  # completed | max_steps | max_tool_calls | loop_detected
    duration_ms: int = 0


class AgentOrchestrator:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        llm: ChatModel | None = None,
        tools: dict[str, BaseTool] | None = None,
    ) -> None:
        self.settings = settings
        self.db = db
        self.memory = ConversationMemory(db, settings.history_window)
        self.tools = tools or build_registry()
        if llm is not None:
            self.llm = llm
        elif settings.effective_mode == "mock":
            self.llm = MockChatModel()
        else:
            self.llm = OpenAIChatModel(settings)

    @property
    def mode(self) -> str:
        return "mock" if isinstance(self.llm, MockChatModel) else "llm"

    # ------------------------------------------------------------------ helpers
    def _system_message(self, conversation_id: str) -> dict[str, Any]:
        docs = self.db.list_documents(conversation_id)
        doc_lines = "\n".join(
            f"- {d['filename']} (id: {d['id']}, {d['char_count']:,} characters)" for d in docs
        ) or NO_DOCUMENTS
        today = datetime.now(timezone.utc).strftime("%A, %d %B %Y")
        return {"role": "system", "content": SYSTEM_PROMPT.format(today=today, documents=doc_lines)}

    def tool_specs(self) -> list[dict[str, Any]]:
        return [t.spec() for t in self.tools.values()]

    def _execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        tool = self.tools.get(call.name)
        if tool is None:
            return ToolResult.failure(f"Unknown tool '{call.name}'. Available: {', '.join(self.tools)}.")
        if call.parse_error:
            return ToolResult.failure(call.parse_error)
        missing = [k for k in tool.parameters.get("required", []) if k not in call.arguments]
        if missing:
            return ToolResult.failure(f"Missing required argument(s): {', '.join(missing)}.")
        try:
            return tool.run(call.arguments, ctx)
        except Exception:  # tools must never crash the agent; details stay in server logs
            logger.exception("Tool %s raised", call.name)
            return ToolResult.failure(f"The {call.name} tool hit an internal error.")

    @staticmethod
    def _assistant_tool_message(response: LLMResponse) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": response.content or "",
            "tool_calls": [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.name, "arguments": c.raw_arguments or json.dumps(c.arguments)},
                }
                for c in response.tool_calls
            ],
        }

    # ------------------------------------------------------------------ main loop
    def run(self, conversation_id: str, user_message: str) -> AgentRun:
        started = time.perf_counter()
        ctx = ToolContext(conversation_id=conversation_id, db=self.db, settings=self.settings)
        messages: list[dict[str, Any]] = [self._system_message(conversation_id)]
        messages += self.memory.load_context(conversation_id)
        messages.append({"role": "user", "content": user_message})

        specs = self.tool_specs()
        trace: list[dict[str, Any]] = []
        seen: dict[str, int] = {}
        tool_calls = 0
        stop_reason = "completed"
        reply: str | None = None
        step = 0

        for step in range(1, self.settings.max_agent_steps + 1):
            response = self.llm.complete(messages, specs, allow_tools=True)
            if not response.tool_calls:
                reply = response.content
                break

            messages.append(self._assistant_tool_message(response))
            for call in response.tool_calls:
                signature = f"{call.name}:{json.dumps(call.arguments, sort_keys=True)}"
                seen[signature] = seen.get(signature, 0) + 1
                t0 = time.perf_counter()
                if tool_calls >= self.settings.max_tool_calls:
                    result = ToolResult.failure("Tool-call limit reached for this request; tool not executed.")
                    stop_reason = "max_tool_calls"
                elif seen[signature] > MAX_IDENTICAL_CALLS:
                    result = ToolResult.failure("Repeated identical tool call blocked (loop protection).")
                    stop_reason = "loop_detected"
                else:
                    result = self._execute(call, ctx)
                    tool_calls += 1
                elapsed = int((time.perf_counter() - t0) * 1000)

                tool = self.tools.get(call.name)
                trace.append({
                    "step": step,
                    "tool": call.name,
                    "label": tool.label if tool else call.name,
                    "arguments": call.arguments,
                    "status": result.status,
                    "summary": (tool.summarize(result) if tool else result.error or "")[:300],
                    "duration_ms": elapsed,
                })
                content = json.dumps({"tool": call.name, **result.to_payload()}, default=str)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": content[:MAX_TOOL_OUTPUT_CHARS],
                })

            if stop_reason in {"max_tool_calls", "loop_detected"}:
                break
        else:
            stop_reason = "max_steps"

        if reply is None:
            # Budget exhausted: force a final, tool-free answer from what was gathered.
            # Sent as a user turn: some OpenAI-compatible providers reject mid-thread system messages.
            messages.append({"role": "user", "content": FINALIZE_INSTRUCTION})
            final = self.llm.complete(messages, specs, allow_tools=False)
            reply = final.content
            if stop_reason == "completed":
                stop_reason = "max_steps"

        if not reply or not reply.strip():
            reply = "I wasn't able to produce an answer for that request. Please try rephrasing it."

        return AgentRun(
            reply=reply.strip(),
            trace=trace,
            plan=self.db.get_plan(conversation_id),
            steps=step,
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
