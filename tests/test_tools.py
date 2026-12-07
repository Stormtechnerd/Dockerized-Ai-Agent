from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from app.tools.calculator import CalculationError, CalculatorTool, evaluate
from app.tools.datetime_tool import DateTimeTool
from app.tools.document_reader import (
    DocumentExtractionError,
    DocumentReaderTool,
    extract_text,
    extractive_summary,
    search_chunks,
)
from app.tools.task_planner import TaskPlannerTool, decompose
from app.tools.web_search import WebSearchTool
from tests.conftest import make_pdf


# ----------------------------------------------------------------------------- calculator
@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("2 + 3 * 4", 14),
        ("(1250 * 0.18) + sqrt(144)", 237),
        ("2^10", 1024),
        ("15% of 80", 12),
        ("(1250 * 18%) + sqrt(144)", 237),
        ("10 % 3", 1),
        ("10 / 4", 2.5),
        ("factorial(5)", 120),
        ("-3 ** 2", -9),
        ("1,000,000 / 1000", 1000),
        ("round(pi, 4)", 3.1416),
    ],
)
def test_calculator_evaluates(expr, expected):
    assert evaluate(expr) == expected


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('dir')",
        "open('x')",
        "1/0",
        "2 ** 99999999",
        "9 ** 9 ** 9",
        "factorial(100000)",
        "abc + 1",
        "",
        "1 +",
        "[1, 2, 3]",
        "x" * 400,
    ],
)
def test_calculator_rejects_unsafe_or_invalid(expr):
    with pytest.raises(CalculationError):
        evaluate(expr)


def test_calculator_tool_envelope(ctx):
    ok = CalculatorTool().run({"expression": "6*7"}, ctx)
    assert ok.ok and ok.data["result"] == 42 and ok.status == "success"
    bad = CalculatorTool().run({"expression": "1/0"}, ctx)
    assert not bad.ok and bad.status == "error" and "division by zero" in bad.error


# ----------------------------------------------------------------------------- datetime
FIXED = datetime(2026, 12, 7, 10, 30, tzinfo=timezone.utc)


@pytest.fixture
def dt_tool():
    return DateTimeTool(now_fn=lambda: FIXED)


def test_datetime_now(dt_tool, ctx):
    r = dt_tool.run({"action": "now"}, ctx)
    assert r.ok and r.data["date"] == "2026-12-07" and r.data["weekday"] == "Monday"
    r = dt_tool.run({"action": "now", "timezone": "Asia/Kolkata"}, ctx)
    assert r.data["time"] == "16:00:00"


def test_datetime_difference_and_add(dt_tool, ctx):
    r = dt_tool.run({"action": "difference", "start": "today", "end": "2027-01-01"}, ctx)
    assert r.ok and r.data["days"] == 25 and r.data["direction"] == "future"
    r = dt_tool.run({"action": "difference", "start": "1 March 2026", "end": "March 15, 2026"}, ctx)
    assert r.data["days"] == 14 and r.data["business_days"] == 10
    r = dt_tool.run({"action": "add", "date": "2026-12-07", "weeks": 2}, ctx)
    assert r.data["date"] == "2026-12-21"
    r = dt_tool.run({"action": "weekday", "date": "2026-12-25"}, ctx)
    assert r.data["weekday"] == "Friday"


def test_datetime_errors(dt_tool, ctx):
    assert not dt_tool.run({"action": "now", "timezone": "Mars/Base"}, ctx).ok
    assert not dt_tool.run({"action": "difference", "end": "not a date"}, ctx).ok
    assert not dt_tool.run({"action": "explode"}, ctx).ok


# ----------------------------------------------------------------------------- task planner
def test_decompose_explicit_and_template():
    steps = decompose("Research Docker, then write a Dockerfile, then deploy the container")
    assert steps == ["Research Docker", "Write a Dockerfile", "Deploy the container"]
    listed = decompose("Plan:\n1. Buy domain\n2. Build site\n3. Launch")
    assert listed == ["Buy domain", "Build site", "Launch"]
    generic = decompose("Create a plan to learn Kubernetes")
    assert len(generic) == 6 and "learn Kubernetes" in generic[0]


def test_task_planner_tracks_progress(ctx):
    tool = TaskPlannerTool()
    created = tool.run({"action": "create", "goal": "Ship v1", "steps": ["Build", "Test", "Release"]}, ctx)
    assert created.ok and created.data["progress"] == {"total": 3, "completed": 0, "in_progress": 0, "pending": 3}
    tool.run({"action": "update", "step_number": 1, "status": "completed"}, ctx)
    updated = tool.run({"action": "update", "step_number": 2, "status": "in_progress"}, ctx)
    assert updated.data["progress"]["completed"] == 1 and updated.data["progress"]["in_progress"] == 1
    got = tool.run({"action": "get"}, ctx)
    assert [s["status"] for s in got.data["plan"]["steps"]] == ["completed", "in_progress", "pending"]
    assert not tool.run({"action": "update", "step_number": 9, "status": "completed"}, ctx).ok
    assert not tool.run({"action": "update", "step_number": 1, "status": "bogus"}, ctx).ok


def test_task_planner_requires_plan(ctx):
    tool = TaskPlannerTool()
    assert tool.run({"action": "get"}, ctx).data["plan"] is None
    assert not tool.run({"action": "update", "step_number": 1, "status": "completed"}, ctx).ok


# ----------------------------------------------------------------------------- documents
REPORT = (
    "Docker containers package an application with its dependencies. "
    "Containers start quickly and run consistently across environments.\n\n"
    "The quarterly revenue grew by 18 percent, driven by the enterprise segment. "
    "Operating costs remained flat compared with the previous quarter.\n\n"
    "Security reviews found no critical vulnerabilities in the deployment pipeline. "
    "The team recommends running containers as a non-root user."
)


def test_extract_text_txt_and_pdf():
    assert "quarterly revenue" in extract_text(REPORT.encode(), "txt")
    pdf = make_pdf(["Annual report for Atlas Corp.", "Revenue grew 18 percent this year."])
    assert "Revenue grew 18 percent" in extract_text(pdf, "pdf")


@pytest.mark.parametrize(
    ("data", "kind"),
    [(b"not a pdf", "pdf"), (b"\x00\x01\x02binary", "txt"), (b"   ", "txt"), (b"%PDF-garbage", "pdf")],
)
def test_extract_text_rejects_bad_input(data, kind):
    with pytest.raises(DocumentExtractionError):
        extract_text(data, kind)


def test_search_and_summary():
    hits = search_chunks(REPORT, "What happened to revenue this quarter?")
    assert hits and "revenue grew" in hits[0]["text"]
    summary = extractive_summary(REPORT, 2)
    assert len(summary) == 2 and all(s in REPORT for s in summary)


def test_document_reader_is_conversation_scoped(ctx, db):
    tool = DocumentReaderTool()
    assert not tool.run({"action": "summarize"}, ctx).ok  # nothing uploaded yet
    db.add_document(ctx.conversation_id, "a" * 32, "report.txt", "txt", "x", 10, REPORT)
    other = db.create_conversation()
    db.add_document(other["id"], "b" * 32, "secret.txt", "txt", "y", 10, "Top secret launch codes.")

    listed = tool.run({"action": "list"}, ctx)
    assert [d["filename"] for d in listed.data["documents"]] == ["report.txt"]
    leaked = tool.run({"action": "read", "document_id": "b" * 32}, ctx)
    assert not leaked.ok and "not found" in leaked.error
    found = tool.run({"action": "search", "question": "security vulnerabilities"}, ctx)
    assert found.ok and "non-root" in found.data["passages"][0]["text"]
    summary = tool.run({"action": "summarize", "document_id": "report.txt"}, ctx)
    assert summary.ok and summary.data["key_sentences"]


# ----------------------------------------------------------------------------- web search
def test_web_search_unavailable_without_key(ctx):
    r = WebSearchTool().run({"query": "docker"}, ctx)
    assert not r.ok and r.status == "unavailable" and "TAVILY_API_KEY" in r.error


def test_web_search_parses_provider_response(ctx):
    ctx.settings.tavily_api_key = "tvly-test"
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "answer": "Docker 30 is the latest release.",
            "results": [{"title": "Docker release notes", "url": "https://docs.docker.com/r", "content": "Notes", "score": 0.9}],
        })

    r = WebSearchTool(transport=httpx.MockTransport(handler)).run({"query": "latest docker", "max_results": 3}, ctx)
    assert r.ok and r.data["results"][0]["url"] == "https://docs.docker.com/r"
    assert seen["auth"] == "Bearer tvly-test" and seen["body"]["max_results"] == 3


@pytest.mark.parametrize(("code", "status"), [(401, "unavailable"), (429, "unavailable"), (500, "error")])
def test_web_search_provider_errors_are_not_successes(ctx, code, status):
    ctx.settings.tavily_api_key = "tvly-test"
    tool = WebSearchTool(transport=httpx.MockTransport(lambda req: httpx.Response(code)))
    r = tool.run({"query": "x"}, ctx)
    assert not r.ok and r.status == status


def test_web_search_timeout(ctx):
    ctx.settings.tavily_api_key = "tvly-test"

    def boom(request):
        raise httpx.ConnectTimeout("slow", request=request)

    r = WebSearchTool(transport=httpx.MockTransport(boom)).run({"query": "x"}, ctx)
    assert r.status == "unavailable" and "timed out" in r.error
