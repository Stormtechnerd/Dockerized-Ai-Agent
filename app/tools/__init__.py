"""Tool registry. Only tools registered here can ever be executed by the agent."""

from __future__ import annotations

from app.tools.base import BaseTool, ToolContext, ToolResult
from app.tools.calculator import CalculatorTool
from app.tools.datetime_tool import DateTimeTool
from app.tools.document_reader import DocumentReaderTool
from app.tools.task_planner import TaskPlannerTool
from app.tools.web_search import WebSearchTool


def build_registry() -> dict[str, BaseTool]:
    tools: list[BaseTool] = [
        CalculatorTool(),
        WebSearchTool(),
        DocumentReaderTool(),
        TaskPlannerTool(),
        DateTimeTool(),
    ]
    return {t.name: t for t in tools}


__all__ = ["BaseTool", "ToolContext", "ToolResult", "build_registry"]
