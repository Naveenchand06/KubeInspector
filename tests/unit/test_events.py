"""ADK Event -> stream event mapping."""

from __future__ import annotations

from google.adk.events import Event
from google.genai import types

from kubeinspector.events import map_adk_event

AGENT = "InvestigatorAgent"


def ev(parts: list[types.Part], author: str = AGENT, partial: bool | None = None) -> Event:
    return Event(author=author, content=types.Content(role="model", parts=parts), partial=partial)


def fc(name: str, args: dict | None = None, id_: str = "c1") -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=name, args=args or {}, id=id_))


def fr(name: str, response: dict, id_: str = "c1") -> types.Part:
    return types.Part(
        function_response=types.FunctionResponse(name=name, response=response, id=id_)
    )


def test_tool_start_with_redacted_args() -> None:
    out = map_adk_event(
        ev([fc("pods_log", {"name": "x", "token": "password=hunter22"})]), agent_name=AGENT
    )
    assert out[0]["type"] == "tool_start" and out[0]["tool"] == "pods_log"
    assert "hunter22" not in str(out)


def test_tool_end_ok_and_denied() -> None:
    ok = map_adk_event(ev([fr("pods_get", {"is_error": False, "output": "..."})]), agent_name=AGENT)
    assert ok == [{"type": "tool_end", "tool": "pods_get", "call_id": "c1", "ok": True}]
    denied = map_adk_event(ev([fr("pods_exec", {"error": "DENIED: nope"})]), agent_name=AGENT)
    assert denied[0]["ok"] is False and denied[0]["note"] == "denied"
    budget = map_adk_event(ev([fr("pods_get", {"error": "BUDGET: stop"})]), agent_name=AGENT)
    assert budget[0]["note"] == "budget"


def test_set_model_response_hidden() -> None:
    assert map_adk_event(ev([fc("set_model_response", {"summary": "x"})]), agent_name=AGENT) == []
    assert map_adk_event(ev([fr("set_model_response", {"summary": "x"})]), agent_name=AGENT) == []


def test_confirmation_request_becomes_approval_required() -> None:
    part = fc(
        "adk_request_confirmation",
        {
            "originalFunctionCall": {
                "name": "resources_scale",
                "args": {"name": "web", "replicas": 0},
            }
        },
    )
    out = map_adk_event(ev([part]), agent_name=AGENT)
    assert out[0]["type"] == "approval_required"
    assert out[0]["tool"] == "resources_scale"


def test_progress_text_but_not_final_answer() -> None:
    progress = ev([types.Part(text="Looking at pods first."), fc("pods_list")])
    out = map_adk_event(progress, agent_name=AGENT)
    assert {"type": "text", "content": "Looking at pods first."} in out
    final = ev([types.Part(text='{"summary": "..."}')])
    assert map_adk_event(final, agent_name=AGENT) == []


def test_other_authors_ignored() -> None:
    assert map_adk_event(ev([types.Part(text="hi")], author="user"), agent_name=AGENT) == []
