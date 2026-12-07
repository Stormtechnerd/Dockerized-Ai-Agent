"""Web research via the Tavily Search API.

Never fabricates results: when no key is configured or the provider fails, the
tool returns an 'unavailable'/'error' status that the agent must surface."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.tools.base import BaseTool, ToolContext, ToolResult

logger = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
MAX_SNIPPET_CHARS = 600


class WebSearchTool(BaseTool):
    name = "web_search"
    label = "Web Research"
    description = (
        "Search the live web for current or factual information and return an answer summary "
        "with source URLs. Use for news, recent events, facts you are unsure of, or any research "
        "request. If the result status is 'unavailable', tell the user search is not available "
        "— never invent search results."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "A focused search query."},
            "max_results": {
                "type": "integer", "minimum": 1, "maximum": 8,
                "description": "Number of sources to return (default 5).",
            },
        },
        "required": ["query"],
        "additionalProperties": False,
    }

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        # `transport` lets tests inject httpx.MockTransport without network access.
        self._transport = transport

    def is_available(self, settings: Any) -> bool:
        return bool(settings.tavily_api_key)

    def run(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.failure("A non-empty search query is required.")
        if len(query) > 400:
            query = query[:400]
        try:
            max_results = max(1, min(8, int(args.get("max_results") or 5)))
        except (TypeError, ValueError):
            max_results = 5

        settings = ctx.settings
        if not settings.tavily_api_key:
            return ToolResult.unavailable(
                "Web search is not configured (TAVILY_API_KEY is missing). "
                "No search was performed, so no web results are available."
            )

        body = {
            "query": query,
            "max_results": max_results,
            "search_depth": "basic",
            "include_answer": True,
        }
        headers = {"Authorization": f"Bearer {settings.tavily_api_key}"}
        try:
            with httpx.Client(
                timeout=settings.search_timeout_seconds, transport=self._transport
            ) as client:
                response = client.post(TAVILY_URL, json=body, headers=headers)
        except httpx.TimeoutException:
            return ToolResult.unavailable("The search provider timed out. No results were retrieved.")
        except httpx.HTTPError as exc:
            logger.warning("web_search transport error: %s", type(exc).__name__)
            return ToolResult.unavailable("The search provider could not be reached. No results were retrieved.")

        if response.status_code in (401, 403):
            return ToolResult.unavailable("The search provider rejected the configured API key.")
        if response.status_code == 429:
            return ToolResult.unavailable("The search provider rate limit was reached. Try again later.")
        if response.status_code >= 400:
            return ToolResult.failure(f"The search provider returned HTTP {response.status_code}.")

        try:
            payload = response.json()
        except ValueError:
            return ToolResult.failure("The search provider returned an unreadable response.")

        results = [
            {
                "title": (item.get("title") or "Untitled").strip(),
                "url": item.get("url", ""),
                "snippet": (item.get("content") or "").strip()[:MAX_SNIPPET_CHARS],
                "score": item.get("score"),
            }
            for item in payload.get("results", [])
            if item.get("url")
        ]
        if not results and not payload.get("answer"):
            return ToolResult.success(query=query, answer=None, results=[], note="No results found.")
        return ToolResult.success(query=query, answer=payload.get("answer"), results=results)

    def summarize(self, result: ToolResult) -> str:
        if result.ok:
            return f"{len(result.data.get('results', []))} sources for “{result.data.get('query')}”"
        return result.error or "failed"
