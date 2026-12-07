from __future__ import annotations

import json

from app.agent.llm import LLMResponse, ToolCall
from app.agent.mock_llm import route
from app.agent.orchestrator import AgentOrchestrator


class ScriptedLLM:
    """Fake model that replays scripted responses and records what it was sent."""

    name = "scripted"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, messages, tools, allow_tools=True):
        self.calls.append({"messages": [dict(m) for m in messages], "allow_tools": allow_tools})
        return self.responses.pop(0)


class LoopingLLM:
    """Model that keeps asking for tools forever unless tools are disallowed."""

    name = "looping"

    def __init__(self, same_args=False):
        self.same_args = same_args
        self.n = 0

    def complete(self, messages, tools, allow_tools=True):
        if not allow_tools:
            return LLMResponse(content="Stopped after hitting limits.")
        self.n += 1
        expr = "1+1" if self.same_args else f"{self.n}+1"
        return LLMResponse(content=None, tool_calls=[ToolCall(id=f"c{self.n}", name="calculator", arguments={"expression": expr})])


def test_orchestrator_executes_tools_and_feeds_results_back(settings, db):
    llm = ScriptedLLM([
        LLMResponse(content=None, tool_calls=[ToolCall(id="c1", name="calculator", arguments={"expression": "21*2"})]),
        LLMResponse(content="The answer is 42."),
    ])
    conv = db.create_conversation()
    run = AgentOrchestrator(settings, db, llm=llm).run(conv["id"], "what is 21*2")

    assert run.reply == "The answer is 42." and run.tool_calls == 1 and run.stop_reason == "completed"
    assert run.trace[0]["tool"] == "calculator" and run.trace[0]["summary"] == "21*2 = 42"
    tool_msg = llm.calls[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1"
    assert json.loads(tool_msg["content"])["data"]["result"] == 42
    assert llm.calls[1]["messages"][-2]["tool_calls"][0]["function"]["name"] == "calculator"


def test_orchestrator_handles_unknown_tool_and_bad_args(settings, db):
    llm = ScriptedLLM([
        LLMResponse(content=None, tool_calls=[
            ToolCall(id="a", name="shell", arguments={"cmd": "rm -rf /"}),
            ToolCall(id="b", name="calculator", arguments={}),
            ToolCall(id="c", name="calculator", arguments={}, parse_error="Tool arguments were not valid JSON."),
        ]),
        LLMResponse(content="done"),
    ])
    run = AgentOrchestrator(settings, db, llm=llm).run(db.create_conversation()["id"], "hi")
    assert [t["status"] for t in run.trace] == ["error", "error", "error"]
    assert "Unknown tool" in json.loads(llm.calls[1]["messages"][-3]["content"])["error"]
    assert run.tool_calls == 3  # every attempt counts against the budget, even rejected ones


def test_orchestrator_enforces_step_limit(settings, db):
    settings.max_agent_steps = 3
    settings.max_tool_calls = 100
    run = AgentOrchestrator(settings, db, llm=LoopingLLM()).run(db.create_conversation()["id"], "loop")
    assert run.stop_reason == "max_steps" and run.steps == 3 and run.reply == "Stopped after hitting limits."


def test_orchestrator_enforces_tool_call_limit(settings, db):
    settings.max_agent_steps = 50
    settings.max_tool_calls = 4
    run = AgentOrchestrator(settings, db, llm=LoopingLLM()).run(db.create_conversation()["id"], "loop")
    assert run.stop_reason == "max_tool_calls" and run.tool_calls == 4


def test_orchestrator_detects_repeated_calls(settings, db):
    run = AgentOrchestrator(settings, db, llm=LoopingLLM(same_args=True)).run(db.create_conversation()["id"], "loop")
    assert run.stop_reason == "loop_detected" and run.tool_calls == 2


def test_history_is_sent_as_context(settings, db):
    conv = db.create_conversation()["id"]
    db.add_message(conv, "user", "My name is Sam.")
    db.add_message(conv, "assistant", "Nice to meet you, Sam.")
    llm = ScriptedLLM([LLMResponse(content="Your name is Sam.")])
    AgentOrchestrator(settings, db, llm=llm).run(conv, "What is my name?")
    roles = [m["role"] for m in llm.calls[0]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


# ----------------------------------------------------------------------------- mock routing
def names(text):
    return [c.name for c in route(text)]


def test_mock_routing():
    assert names("What is (1250 * 18%) + sqrt(144)?") == ["calculator"]
    assert route("calculate 15% of 80")[0].arguments["expression"] == "(15 / 100) * 80"
    assert route("What is (1250 * 18%) + sqrt(144)?")[0].arguments["expression"] == "(1250 * 18%) + sqrt(144)"
    assert route("compute 1,000,000 / 4")[0].arguments["expression"] == "1000000 / 4"
    assert names("How many days until 2027-01-01?") == ["datetime"]
    assert names("what time is it") == ["datetime"]
    assert names("Create a step-by-step plan to launch my website") == ["task_planner"]
    assert names("Create a plan to research Docker, then deploy it") == ["task_planner"]
    assert route("mark step 2 as done")[0].arguments == {"action": "update", "step_number": 2, "status": "completed"}
    assert names("summarize the document") == ["document_reader"]
    assert names("search the latest news about Docker") == ["web_search"]
    assert names("hello there") == []
    assert set(names("Plan a trip budget and calculate 3 * 4500")) == {"calculator", "task_planner"}


def test_mock_agent_end_to_end(settings, db):
    agent = AgentOrchestrator(settings, db)
    assert agent.mode == "mock"
    conv = db.create_conversation()["id"]
    run = agent.run(conv, "What is 12 * 12 + 6?")
    assert "**150**" in run.reply and run.trace[0]["status"] == "success"
    run = agent.run(conv, "Search the web for the latest Python release")
    assert run.trace[0]["status"] == "unavailable" and "unavailable" in run.reply
    assert "Python 3." not in run.reply  # nothing fabricated
