"""Mapping ADK events to KubeInspector's stream events.

A pure function so it can be unit-tested without a model or a cluster. The
same stream feeds the web UI (SSE), the CLI and the MCP server.

Event types (``type`` field):
  metadata · tool_start · tool_end · text · approval_required · security ·
  diagnosis · usage · done · error
"""

from __future__ import annotations

import json
from typing import Any

from kubeinspector.security.redaction import redact_obj

StreamEvent = dict[str, Any]

# Internal tools that are plumbing, not user-visible investigation steps.
_HIDDEN_TOOLS = frozenset({"set_model_response"})
_CONFIRMATION_CALL = "adk_request_confirmation"
_MAX_ARG_CHARS = 160


def _display_args(args: dict[str, Any] | None) -> dict[str, str]:
    if not args:
        return {}
    redacted, _ = redact_obj(args)
    out: dict[str, str] = {}
    for k, v in redacted.items():
        s = v if isinstance(v, str) else json.dumps(v, default=str)
        out[str(k)] = s if len(s) <= _MAX_ARG_CHARS else s[:_MAX_ARG_CHARS] + "…"
    return out


def map_adk_event(event: Any, *, agent_name: str) -> list[StreamEvent]:
    """Translate one ADK ``Event`` into zero or more stream events."""
    out: list[StreamEvent] = []
    calls = event.get_function_calls() or []
    responses = event.get_function_responses() or []

    for call in calls:
        if call.name in _HIDDEN_TOOLS:
            continue
        if call.name == _CONFIRMATION_CALL:
            original = (call.args or {}).get("originalFunctionCall") or {}
            out.append(
                {
                    "type": "approval_required",
                    "tool": original.get("name", "unknown"),
                    "args": _display_args(original.get("args")),
                    "message": (
                        "This write action needs human approval. KubeInspector will not "
                        "run it; review the proposal and apply it yourself if appropriate."
                    ),
                }
            )
            continue
        out.append(
            {
                "type": "tool_start",
                "tool": call.name,
                "call_id": call.id,
                "args": _display_args(call.args),
            }
        )

    for resp in responses:
        if resp.name in _HIDDEN_TOOLS or resp.name == _CONFIRMATION_CALL:
            continue
        body = resp.response or {}
        is_error = bool(body.get("is_error") or body.get("isError") or "error" in body)
        item: StreamEvent = {
            "type": "tool_end",
            "tool": resp.name,
            "call_id": resp.id,
            "ok": not is_error,
        }
        if isinstance(body.get("error"), str) and body["error"].startswith(("DENIED", "BUDGET")):
            item["note"] = body["error"].split(":", 1)[0].lower()
        out.append(item)

    # Free text between tool calls is shown as progress. The final response is
    # the structured Diagnosis (JSON), which is delivered as its own event.
    if (
        event.author == agent_name
        and event.content
        and event.content.parts
        and not responses
        and not event.is_final_response()
    ):
        for part in event.content.parts:
            if part.text and not getattr(part, "thought", False):
                out.append({"type": "text", "content": part.text})
    return out
