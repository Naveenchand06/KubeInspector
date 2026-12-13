"""Per-investigation state: budgets, nonce and audit trail.

Why a ContextVar: one ADK plugin instance serves every concurrent
investigation, so per-request state can't live on the plugin. The service sets
``current_investigation`` before running the agent; asyncio tasks spawned by
ADK inherit it (and share the same mutable object).
"""

from __future__ import annotations

import time
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from kubeinspector.security.untrusted import new_nonce


class BudgetExceededError(RuntimeError):
    """Raised to hard-stop an investigation that blew a budget."""

    def __init__(self, budget: str, limit: float, used: float) -> None:
        super().__init__(f"{budget} budget exceeded ({used:g} > {limit:g})")
        self.budget = budget
        self.limit = limit
        self.used = used


@dataclass
class Budgets:
    max_tool_calls: int = 15
    max_llm_calls: int = 25
    max_total_tokens: int = 200_000
    timeout_seconds: float = 120.0
    # Calls attempted after the tool budget is spent before we hard-stop.
    tool_overrun_grace: int = 3


@dataclass
class InvestigationContext:
    budgets: Budgets = field(default_factory=Budgets)
    investigation_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    nonce: str = field(default_factory=new_nonce)
    started_at: float = field(default_factory=time.monotonic)
    tool_calls: int = 0
    denied_tool_calls: int = 0
    tool_overruns: int = 0
    llm_calls: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    redactions: int = 0
    injection_suspected: list[dict[str, Any]] = field(default_factory=list)
    tools_used: list[str] = field(default_factory=list)
    pending_tool_starts: dict[str, float] = field(default_factory=dict)
    budget_exceeded: str | None = None

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at

    def usage(self) -> dict[str, Any]:
        return {
            "tool_calls": self.tool_calls,
            "denied_tool_calls": self.denied_tool_calls,
            "llm_calls": self.llm_calls,
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "redactions": self.redactions,
            "elapsed_seconds": round(self.elapsed, 3),
            "budget_exceeded": self.budget_exceeded,
        }


current_investigation: ContextVar[InvestigationContext | None] = ContextVar(
    "kubeinspector_investigation", default=None
)
