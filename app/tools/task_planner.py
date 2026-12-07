"""Task planning: decompose goals into steps and track their progress per conversation."""

from __future__ import annotations

import re
from typing import Any

from app.tools.base import BaseTool, ToolContext, ToolResult

STATUSES = ("pending", "in_progress", "completed")
MAX_STEPS = 15

_GENERIC_TEMPLATE = [
    "Clarify the objective, scope and success criteria",
    "Gather the information, tools and resources required",
    "Break the work into concrete deliverables and schedule them",
    "Execute the core work",
    "Review the results and verify quality",
    "Summarize outcomes and decide next steps",
]


def decompose(goal: str) -> list[str]:
    """Heuristically split an instruction into actionable steps.

    Explicit structure (numbered/bulleted lines, 'then', ';', 'and') is honoured;
    otherwise a generic, clearly-labelled project template is used."""
    text = goal.strip()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    listed = [re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", ln) for ln in lines if re.match(r"^\s*(?:\d+[.)]|[-*•])\s+", ln)]
    if len(listed) >= 2:
        return [s[:200] for s in listed][:MAX_STEPS]

    body = re.sub(
        r"^(please\s+)?(help me\s+|can you\s+|i want to\s+|i need to\s+)?"
        r"(create|make|build|give me)?\s*(a\s+)?(step[- ]by[- ]step\s+)?(plan|roadmap|steps)?\s*(to|for)?\s*",
        "", text, flags=re.I,
    ).strip(" .:")
    parts = re.split(r"\s*(?:;|,?\s+and then\s+|,?\s+then\s+|,\s*after that\s+|\.\s+)\s*", body, flags=re.I)
    parts = [p.strip(" .,") for p in parts if len(p.strip(" .,")) > 3]
    if len(parts) < 2:
        parts = [p.strip(" .,") for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", body) if len(p.strip(" .,")) > 3]
    if len(parts) >= 2:
        return [p[0].upper() + p[1:] for p in parts][:MAX_STEPS]
    topic = body or text
    return [f"{step} — {topic}" if i == 0 else step for i, step in enumerate(_GENERIC_TEMPLATE)]


def progress(steps: list[dict[str, Any]]) -> dict[str, int]:
    done = sum(1 for s in steps if s["status"] == "completed")
    active = sum(1 for s in steps if s["status"] == "in_progress")
    return {"total": len(steps), "completed": done, "in_progress": active, "pending": len(steps) - done - active}


class TaskPlannerTool(BaseTool):
    name = "task_planner"
    label = "Task Planner"
    description = (
        "Create and track a step-by-step execution plan for the current conversation. "
        "Actions: 'create' (goal + optional explicit steps; replaces any existing plan), "
        "'update' (set a step's status to pending, in_progress or completed), 'get' (show the plan). "
        "Use 'create' for complex or multi-part requests; provide your own concise steps when you can."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["create", "update", "get"]},
            "goal": {"type": "string", "description": "The overall objective (for 'create')."},
            "steps": {
                "type": "array", "items": {"type": "string"}, "maxItems": MAX_STEPS,
                "description": "Optional ordered step titles (for 'create').",
            },
            "step_number": {"type": "integer", "minimum": 1, "description": "Step to update."},
            "status": {"type": "string", "enum": list(STATUSES)},
        },
        "required": ["action"],
        "additionalProperties": False,
    }

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        action = str(args.get("action", "")).strip().lower()
        if action == "create":
            goal = str(args.get("goal", "")).strip()
            if not goal:
                return ToolResult.failure("'create' requires a goal.")
            raw_steps = args.get("steps") or []
            if not isinstance(raw_steps, list):
                return ToolResult.failure("'steps' must be a list of strings.")
            titles = [str(s).strip()[:200] for s in raw_steps if str(s).strip()][:MAX_STEPS]
            generated = not titles
            if generated:
                titles = decompose(goal)
            steps = [{"number": i + 1, "title": t, "status": "pending"} for i, t in enumerate(titles)]
            plan = ctx.db.save_plan(ctx.conversation_id, goal[:500], steps)
            return ToolResult.success(action="create", plan=plan, progress=progress(steps), auto_generated=generated)

        plan = ctx.db.get_plan(ctx.conversation_id)
        if action == "get":
            if not plan:
                return ToolResult.success(action="get", plan=None, note="No plan exists in this conversation yet.")
            return ToolResult.success(action="get", plan=plan, progress=progress(plan["steps"]))
        if action == "update":
            if not plan:
                return ToolResult.failure("There is no plan to update. Create one first.")
            status = str(args.get("status", "")).strip().lower()
            if status not in STATUSES:
                return ToolResult.failure(f"status must be one of {', '.join(STATUSES)}.")
            try:
                number = int(args.get("step_number"))
            except (TypeError, ValueError):
                return ToolResult.failure("'update' requires a valid step_number.")
            steps = plan["steps"]
            if not 1 <= number <= len(steps):
                return ToolResult.failure(f"step_number must be between 1 and {len(steps)}.")
            steps[number - 1]["status"] = status
            plan = ctx.db.save_plan(ctx.conversation_id, plan["goal"], steps)
            return ToolResult.success(
                action="update", updated_step=number, plan=plan, progress=progress(steps)
            )
        return ToolResult.failure("action must be one of: create, update, get.")

    def summarize(self, result: ToolResult) -> str:
        if not result.ok:
            return result.error or "failed"
        p = result.data.get("progress")
        if not p:
            return result.data.get("note", "no plan")
        verb = {"create": "Created", "update": "Updated", "get": "Loaded"}[result.data["action"]]
        return f"{verb} plan · {p['completed']}/{p['total']} steps done"
