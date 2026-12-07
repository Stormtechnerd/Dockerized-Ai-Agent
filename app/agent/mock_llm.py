"""Deterministic stand-in for a language model, used when no API key is configured.

It decides which tools to call with transparent keyword rules and composes the final
answer *only* from real tool outputs. Tools are executed for real by the orchestrator;
nothing here invents results."""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from app.agent.llm import LLMResponse, ToolCall
from app.agent.prompts import FINALIZE_INSTRUCTION

MOCK_NOTICE = (
    "\n\n---\n*Mock mode: no language model is configured, so tools were selected by rules and "
    "this answer was assembled from the real tool outputs above. Set `OPENAI_API_KEY` for full reasoning.*"
)

_MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_RE = re.compile(
    rf"\b(\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS}\s+\d{{4}}|{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}|today|tomorrow|yesterday)\b",
    re.I,
)
_MATH_FUNCS = r"sqrt|cbrt|sin|cos|tan|log10|log2|log|ln|exp|abs|round|floor|ceil|factorial"
_MATH_TOKEN = re.compile(rf"(?:{_MATH_FUNCS}|\bpi\b|\d+(?:\.\d+)?|\*\*|[-+*/^%(),×÷])", re.I)
_BINARY_MATH = re.compile(r"\d\s*(?:[-+*/^×÷]|\*\*)\s*[\d(]|(?:" + _MATH_FUNCS + r")\s*\(|\d+(?:\.\d+)?\s*%\s*of\s*\d", re.I)


def _call(name: str, **arguments: Any) -> ToolCall:
    return ToolCall(id=f"mock_{uuid.uuid4().hex[:10]}", name=name, arguments=arguments,
                    raw_arguments=json.dumps(arguments))


def _extract_expression(text: str) -> str | None:
    lowered = text.lower()
    m = re.search(r"(?:calculate|compute|evaluate|solve|what(?:'s| is)|how much is)\s+(.*)", lowered)
    segment = m.group(1) if m else lowered
    segment = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)", r"(\1/100)*\2", segment)
    segment = re.sub(r"\b(?:plus)\b", "+", segment)
    segment = re.sub(r"\b(?:minus)\b", "-", segment)
    segment = re.sub(r"\b(?:times|multiplied by)\b", "*", segment)
    segment = re.sub(r"\b(?:divided by|over)\b", "/", segment)
    # stop at the first clause that is clearly not math ("and then ...", "and plan ...")
    segment = re.split(r"\band\b(?!\s*\d)|\bthen\b|[?;]", segment)[0]
    segment = re.sub(r"(?<=\d),(?=\d{3}\b)", "", segment)  # 1,000,000 -> 1000000
    expr = " ".join(_MATH_TOKEN.findall(segment))
    expr = re.sub(r"\(\s+", "(", expr)
    expr = re.sub(r"\s+\)", ")", expr)
    expr = re.sub(rf"\b({_MATH_FUNCS})\s+\(", r"\1(", expr)
    expr = re.sub(r"(\d)\s+%", r"\1%", expr)
    expr = re.sub(r"\s*,\s*", ", ", expr).strip(" ,")
    return expr if re.search(r"\d", expr) else None


def route(text: str) -> list[ToolCall]:
    """Pick tools for a user message using keyword rules."""
    t = text.lower().strip()
    calls: list[ToolCall] = []

    # Plan progress updates are exclusive intents.
    m = re.search(r"(?:mark|set|complete|completed|finish|finished|done with)\D{0,20}step\s*#?(\d+)(.*)", t)
    if m:
        tail = m.group(2)
        status = "in_progress" if re.search(r"progress|start", tail + t[: m.start()]) else (
            "pending" if "pending" in tail else "completed")
        return [_call("task_planner", action="update", step_number=int(m.group(1)), status=status)]
    m = re.search(r"\bstart(?:ing)?\s+step\s*#?(\d+)", t)
    if m:
        return [_call("task_planner", action="update", step_number=int(m.group(1)), status="in_progress")]
    if re.search(r"\b(show|view|what(?:'s| is))\b.*\b(plan|progress)\b|\bplan status\b", t) and not re.search(r"\b(create|make|build)\b", t):
        return [_call("task_planner", action="get")]

    without_dates = _DATE_RE.sub(" ", t)  # "2027-01-01" is a date, not subtraction
    has_math = bool(_BINARY_MATH.search(without_dates)) or bool(re.search(r"\b(calculate|compute|evaluate)\b", t))
    if has_math:
        expr = _extract_expression(text)
        if expr:
            calls.append(_call("calculator", expression=expr))

    dates = _DATE_RE.findall(text)
    is_time = re.search(r"\b(time is it|current time|what time|today'?s date|what(?:'s| is) the date|what day|date today|day is it)\b", t)
    is_diff = re.search(r"\b(days? (until|till|between|since|left|from)|how (many|long)\b.*\b(days?|weeks?)\b)", t)
    if is_diff and dates:
        concrete = [d for d in dates if d.lower() not in {"today"}]
        if len(dates) >= 2:
            start, end = dates[0], dates[1]
        else:
            start, end = ("today", concrete[0]) if re.search(r"until|till|left|from now", t) or not re.search(r"since", t) else (concrete[0], "today")
        calls.append(_call("datetime", action="difference", start=start, end=end))
    elif re.search(r"\b(what day of the week|which day)\b", t) and dates:
        calls.append(_call("datetime", action="weekday", date=dates[0]))
    elif is_time:
        tz = re.search(r"\bin\s+([A-Z][a-z]+/[A-Z][A-Za-z_]+)", text)
        calls.append(_call("datetime", action="now", **({"timezone": tz.group(1)} if tz else {})))

    if re.search(r"\b(plan|roadmap|step[- ]by[- ]step|break (it|this|down)|steps to|how (do|can|should) i)\b", t):
        calls.append(_call("task_planner", action="create", goal=text.strip()))

    if re.search(r"\b(document|uploaded|the file|pdf|this file|my file|the text)\b", t) or re.match(r"^summari[sz]e\b", t):
        if re.search(r"\bsummar", t):
            calls.append(_call("document_reader", action="summarize"))
        elif re.search(r"\b(list|which|what) (documents|files)\b", t):
            calls.append(_call("document_reader", action="list"))
        else:
            calls.append(_call("document_reader", action="search", question=text.strip()))

    explicit_search = re.search(r"\b(search|research|look up|google|find (out|information|info)|latest|news|current events)\b", t)
    question_like = re.search(r"^(who|what|where|when|why|which)\b", t)
    planning = any(c.name == "task_planner" for c in calls)
    if planning and not re.search(r"\b(search|look up|google)\b", t):
        explicit_search = None  # "plan to research X" is a step in the plan, not a search request
    if explicit_search or (question_like and not calls):
        query = re.sub(r"^(please\s+)?(can you\s+)?(search( the web)?( for)?|research|look up|google|find out( about)?)\s*", "", t).strip(" ?.")
        calls.append(_call("web_search", query=query or t))
    return calls


def _fmt_result(name: str, payload: dict[str, Any]) -> str:
    status = payload.get("status")
    if status == "unavailable":
        label = "Web search" if name == "web_search" else name
        return f"### ⚠️ {label} unavailable\n{payload.get('error')}\nI did not make up any results to fill the gap."
    if not payload.get("ok"):
        return f"### ❌ `{name}` failed\n{payload.get('error')}"
    d = payload.get("data", {})
    if name == "calculator":
        return f"### 🧮 Calculation\n`{d['expression']}` = **{d['formatted']}**"
    if name == "datetime":
        a = d["action"]
        if a == "now":
            return f"### 🕒 Current date & time\n**{d['human']}** ({d['timezone']})"
        if a == "difference":
            when = "away" if d["direction"] == "future" else "ago"
            return (f"### 📅 Date difference\nFrom **{d['start']}** to **{d['end']}**: **{abs(d['days'])} days** "
                    f"{when} (≈ {abs(d['weeks'])} weeks, {abs(d['business_days'])} business days).")
        if a == "add":
            return f"### 📅 Date offset\n{d['base']} → **{d['human']}**"
        return f"### 📅 Weekday\n{d['date']} is a **{d['weekday']}**."
    if name == "task_planner":
        plan = d.get("plan")
        if not plan:
            return f"### 🗂️ Plan\n{d.get('note', 'No plan yet.')}"
        icon = {"completed": "✅", "in_progress": "🔄", "pending": "⬜"}
        steps = "\n".join(f"- {icon[s['status']]} **{s['number']}.** {s['title']}" for s in plan["steps"])
        p = d["progress"]
        head = {"create": "Execution plan created", "update": f"Step {d.get('updated_step')} updated", "get": "Current plan"}[d["action"]]
        note = "\n\n_Steps were derived heuristically from your request._" if d.get("auto_generated") else ""
        return f"### 🗂️ {head}\n**Goal:** {plan['goal']}\n\n{steps}\n\nProgress: **{p['completed']}/{p['total']}** completed.{note}"
    if name == "document_reader":
        a = d["action"]
        if a == "list":
            docs = d["documents"]
            if not docs:
                return "### 📄 Documents\nNo documents uploaded in this conversation."
            return "### 📄 Documents\n" + "\n".join(f"- **{x['filename']}** ({x['char_count']:,} chars)" for x in docs)
        if a == "summarize":
            bullets = "\n".join(f"- {s}" for s in d["key_sentences"]) or "- (no complete sentences found)"
            return f"### 📄 Summary of {d['filename']}\nKey sentences extracted from the document:\n{bullets}"
        if a == "search":
            if not d["passages"]:
                return f"### 📄 {d['filename']}\nNo passages in the document matched your question."
            quotes = "\n\n".join(
                "> " + re.sub(r"\n\s*\n?", "\n> ", p["text"][:600].strip()) for p in d["passages"][:3]
            )
            return f"### 📄 Relevant passages from {d['filename']}\n{quotes}"
        return f"### 📄 {d['filename']}\n{d['text'][:1500]}"
    if name == "web_search":
        parts = [f"### 🌐 Web research: {d['query']}"]
        if d.get("answer"):
            parts.append(d["answer"])
        if d.get("results"):
            parts.append("**Sources**\n" + "\n".join(f"- [{r['title']}]({r['url']}) — {r['snippet'][:180]}" for r in d["results"]))
        if d.get("note"):
            parts.append(d["note"])
        return "\n\n".join(parts)
    return f"### {name}\n```json\n{json.dumps(d, indent=2)[:1500]}\n```"


HELP_TEXT = (
    "Hi! I'm **Atlas**, your research & task agent. I can:\n\n"
    "- 🧮 **Calculate** — *“What is (1250 * 18%) + sqrt(144)?”*\n"
    "- 📅 **Work with dates** — *“How many days until 2027-01-01?”*\n"
    "- 🗂️ **Plan tasks** — *“Create a plan to launch a portfolio website”*, then *“mark step 1 done”*\n"
    "- 📄 **Analyze documents** — upload a PDF/TXT, then *“summarize the document”*\n"
    "- 🌐 **Research the web** — *“Search for the latest Docker release”* (needs `TAVILY_API_KEY`)"
)


class MockChatModel:
    name = "mock-rules-v1"

    def complete(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]], allow_tools: bool = True
    ) -> LLMResponse:
        last_user_idx = max(
            i for i, m in enumerate(messages)
            if m["role"] == "user" and m["content"] != FINALIZE_INSTRUCTION
        )
        user_text = str(messages[last_user_idx]["content"])
        tool_messages = [m for m in messages[last_user_idx + 1 :] if m["role"] == "tool"]

        if not tool_messages:
            calls = route(user_text) if allow_tools else []
            available = {t["function"]["name"] for t in tools}
            calls = [c for c in calls if c.name in available]
            if calls:
                return LLMResponse(content=None, tool_calls=calls)
            return LLMResponse(content=HELP_TEXT + MOCK_NOTICE)

        sections = []
        for m in tool_messages:
            payload = json.loads(m["content"])
            sections.append(_fmt_result(payload.get("tool", "tool"), payload))
        return LLMResponse(content="\n\n".join(sections) + MOCK_NOTICE)
