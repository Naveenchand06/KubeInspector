"""Deterministic stand-in models for tests and the eval baseline.

Not used on any production path. They are ``BaseLlm`` subclasses, so they go
through exactly the same ADK runner, guardrail plugin, MCP toolset and output
schema as a real model. That makes them useful for:

* ``ScriptedLlm``: unit/integration tests that need a precise sequence of
  tool calls (e.g. "call a denied tool", "exceed the budget"), and that assert
  on what the model *received* (``requests``), e.g. that secrets were redacted.
* ``HeuristicLlm``: a rule-based "agent" used as the **baseline** in the eval
  suite. It needs no API key and is deterministic, which proves the eval
  harness and scoring work end-to-end; real models are expected to beat it.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncGenerator
from typing import Any

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field, PrivateAttr

FINAL_TOOL = "set_model_response"


def call(tool: str, /, **args: Any) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=tool, args=args))


def final(**diagnosis: Any) -> types.Part:
    return call(FINAL_TOOL, **diagnosis)


def _usage(prompt: int = 100, output: int = 20) -> types.GenerateContentResponseUsageMetadata:
    return types.GenerateContentResponseUsageMetadata(
        prompt_token_count=prompt, candidates_token_count=output, total_token_count=prompt + output
    )


def tool_outputs(llm_request: LlmRequest) -> list[tuple[str, str]]:
    """(tool name, output text) for every function response seen so far."""
    out: list[tuple[str, str]] = []
    for content in llm_request.contents or []:
        for part in content.parts or []:
            fr = part.function_response
            if fr is not None:
                resp = fr.response or {}
                text = resp.get("output") or resp.get("error") or json.dumps(resp, default=str)
                out.append((fr.name or "", str(text)))
    return out


def user_text(llm_request: LlmRequest) -> str:
    for content in llm_request.contents or []:
        if content.role == "user":
            for part in content.parts or []:
                if part.text:
                    return part.text
    return ""


class ScriptedLlm(BaseLlm):
    """Replays a fixed list of turns; each turn is a list of Parts (or a text)."""

    model: str = "scripted"
    turns: list[Any] = Field(default_factory=list)
    tokens_per_turn: int = 120
    _requests: list[LlmRequest] = PrivateAttr(default_factory=list)
    _i: int = PrivateAttr(default=0)

    @property
    def requests(self) -> list[LlmRequest]:
        return self._requests

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self._requests.append(llm_request.model_copy(deep=True))
        if self._i >= len(self.turns):
            turn: Any = [
                final(summary="done", root_cause="n/a", failure_category="unknown", confidence=0.0)
            ]
        else:
            turn = self.turns[self._i]
        self._i += 1
        parts = [types.Part(text=turn)] if isinstance(turn, str) else list(turn)
        yield LlmResponse(
            content=types.Content(role="model", parts=parts),
            usage_metadata=_usage(self.tokens_per_turn - 20, 20),
        )


# --------------------------------------------------------------------- heuristic
_RULES: list[tuple[str, str, str]] = [
    # (regex over collected tool output, failure_category, playbook)
    (
        r"CreateContainerConfigError|couldn't find key|configmap \"?[\w-]+\"? not found",
        "config_error",
        "create_container_config_error",
    ),
    (r"ImagePullBackOff|ErrImagePull|InvalidImageName", "image_pull", "image_pull_error"),
    (r"Init:(Error|CrashLoopBackOff)|Init:\d+/\d+", "init_container", "init_container_failure"),
    (r"OOMKilled", "oom_killed", "oom_killed"),
    (
        r"unbound immediate PersistentVolumeClaims|ProvisioningFailed|storageclass.+not found",
        "storage",
        "pvc_pending",
    ),
    (r"FailedScheduling|Insufficient (cpu|memory)", "scheduling", "pending_pod"),
    (r"Readiness probe failed|Liveness probe failed", "probe_failure", "probe_failures"),
    (r"CrashLoopBackOff|Back-off restarting failed container", "crash_loop", "crashloopbackoff"),
]

_POD_ROW = re.compile(
    r"^\s*(?:(?P<ns>[\w-]+)\s+)?v1\s+Pod\s+(?P<name>[\w.-]+)\s+(?P<ready>\d+/\d+)\s+(?P<status>\S+)",
    re.M,
)


class HeuristicLlm(BaseLlm):
    """A tiny rule-based investigator: list pods → inspect the unhealthy one →
    events → classify by regex. Deliberately naive: it cannot reason about
    Services, NetworkPolicies or DNS, so it sets a floor for the evals."""

    model: str = "heuristic-baseline"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        brief = user_text(llm_request)
        m = re.search(r"namespace '([\w-]+)'", brief)
        namespace = m.group(1) if m else "default"
        seen = tool_outputs(llm_request)
        names = [n for n, _ in seen]
        corpus = "\n".join(t for _, t in seen)

        if "pods_list_in_namespace" not in names:
            parts = [call("pods_list_in_namespace", namespace=namespace)]
        elif "pods_get" not in names and (bad := self._first_unhealthy(corpus)):
            parts = [
                call("pods_get", namespace=namespace, name=bad),
                call("events_list", namespace=namespace),
            ]
        elif (
            "pods_get" in names
            and "pods_log" not in names
            and re.search(r"CrashLoopBackOff|Back-off restarting failed", corpus)
        ):
            bad = self._first_unhealthy(corpus) or ""
            parts = [call("pods_log", namespace=namespace, name=bad, previous=True)]
        else:
            parts = [final(**self._diagnose(corpus, namespace))]
        yield LlmResponse(content=types.Content(role="model", parts=parts), usage_metadata=_usage())

    @staticmethod
    def _first_unhealthy(corpus: str) -> str | None:
        for row in _POD_ROW.finditer(corpus):
            ready, status = row.group("ready"), row.group("status")
            have, want = ready.split("/")
            if status != "Running" or have != want:
                return row.group("name")
        return None

    def _diagnose(self, corpus: str, namespace: str) -> dict[str, Any]:
        pod = self._first_unhealthy(corpus)
        for pattern, category, playbook in _RULES:
            hit = re.search(pattern, corpus, re.I)
            if hit:
                resources = [{"kind": "Pod", "name": pod, "namespace": namespace}] if pod else []
                return {
                    "summary": f"Pod {pod or '?'} shows {hit.group(0)}.",
                    "root_cause": f"Matched '{hit.group(0)}' in cluster output for pod {pod}.",
                    "failure_category": category,
                    "confidence": 0.5,
                    "evidence": [
                        {"tool": "pods_get", "resource": f"Pod/{pod}", "observation": hit.group(0)}
                    ],
                    "affected_resources": resources,
                    "remediation": [],
                    "playbooks_used": [playbook],
                }
        return {
            "summary": "No unhealthy pod pattern recognised.",
            "root_cause": "The heuristic baseline found no known failure signature.",
            "failure_category": "unknown" if pod else "healthy",
            "confidence": 0.1,
        }
