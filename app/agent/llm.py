"""Language-model adapters. Both adapters share one interface so the orchestrator
runs the identical tool loop in live and mock mode."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.config import Settings

logger = logging.getLogger(__name__)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]
    raw_arguments: str = ""
    parse_error: str | None = None


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMError(RuntimeError):
    """Raised with a message that is safe to show to end users."""


class ChatModel(Protocol):
    name: str

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], allow_tools: bool = True
    ) -> LLMResponse: ...


def parse_arguments(raw: str | None) -> tuple[dict[str, Any], str | None]:
    if not raw:
        return {}, None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}, "Tool arguments were not valid JSON."
    if not isinstance(value, dict):
        return {}, "Tool arguments must be a JSON object."
    return value, None


class OpenAIChatModel:
    """Any OpenAI-compatible Chat Completions endpoint (OpenAI, Azure, Gemini, Ollama...)."""

    def __init__(self, settings: Settings) -> None:
        from openai import OpenAI  # imported lazily so mock mode has no hard dependency at import

        self.name = settings.openai_model
        self._client = OpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url or None,
            timeout=settings.llm_timeout_seconds,
            max_retries=1,
        )

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], allow_tools: bool = True
    ) -> LLMResponse:
        import openai

        kwargs: dict[str, Any] = {"model": self.name, "messages": messages}
        if tools and allow_tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.AuthenticationError as exc:
            raise LLMError("The AI provider rejected the API key. Check OPENAI_API_KEY.") from exc
        except openai.RateLimitError as exc:
            raise LLMError("The AI provider rate limit or quota was reached. Try again later.") from exc
        except openai.APITimeoutError as exc:
            raise LLMError("The AI provider timed out. Please try again.") from exc
        except openai.APIConnectionError as exc:
            raise LLMError("Could not connect to the AI provider.") from exc
        except openai.NotFoundError as exc:
            raise LLMError(f"Model '{self.name}' was not found at the AI provider. Check OPENAI_MODEL.") from exc
        except openai.APIStatusError as exc:
            logger.warning("LLM provider HTTP %s", exc.status_code)
            raise LLMError(f"The AI provider returned an error (HTTP {exc.status_code}).") from exc

        if not response.choices:
            raise LLMError("The AI provider returned an empty response.")
        message = response.choices[0].message
        calls = []
        for tc in message.tool_calls or []:
            if getattr(tc, "type", "function") != "function":
                continue
            args, err = parse_arguments(tc.function.arguments)
            calls.append(
                ToolCall(id=tc.id, name=tc.function.name, arguments=args,
                         raw_arguments=tc.function.arguments or "", parse_error=err)
            )
        return LLMResponse(content=message.content, tool_calls=calls)
