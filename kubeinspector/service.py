"""InvestigationService: the one code path behind the web API, CLI and MCP server.

Owns the ADK Runner, the guardrail plugin and the per-investigation context,
and turns an ADK run into a stream of KubeInspector events ending in a
validated ``Diagnosis``. Interfaces stay thin adapters over this, so security
controls can't differ between them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.apps import App
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types
from pydantic import ValidationError

from kubeinspector import telemetry
from kubeinspector.agents.investigator import (
    AGENT_NAME,
    OUTPUT_KEY,
    build_brief,
    build_investigator_agent,
)
from kubeinspector.config import Settings
from kubeinspector.events import StreamEvent, map_adk_event
from kubeinspector.schemas import Diagnosis, FailureCategory
from kubeinspector.security.budget import (
    BudgetExceededError,
    Budgets,
    InvestigationContext,
    current_investigation,
)
from kubeinspector.security.guard_plugin import GuardrailPlugin
from kubeinspector.security.redaction import redact_text

if TYPE_CHECKING:
    from google.adk.models.base_llm import BaseLlm
    from google.adk.plugins.base_plugin import BasePlugin
    from google.adk.tools.base_toolset import BaseToolset

logger = logging.getLogger(__name__)
APP_NAME = "kubeinspector"


class ServiceBusyError(RuntimeError):
    """Too many concurrent investigations (maps to HTTP 429)."""


class DailyBudgetExhaustedError(RuntimeError):
    """Demo-mode daily LLM spend cap reached (maps to HTTP 429)."""


@dataclass
class DailyTokenLedger:
    """Process-local daily token counter for the demo-mode spend cap.

    Single-replica by design (the demo runs one replica); a multi-replica
    deployment would need a shared store, documented in docs/demo-mode.md.
    """

    limit: int
    day: str = field(default_factory=lambda: datetime.now(UTC).date().isoformat())
    used: int = 0

    def _roll(self) -> None:
        today = datetime.now(UTC).date().isoformat()
        if today != self.day:
            self.day, self.used = today, 0

    def check(self) -> None:
        self._roll()
        if self.limit and self.used >= self.limit:
            raise DailyBudgetExhaustedError("daily LLM token budget exhausted")

    def add(self, tokens: int) -> None:
        self._roll()
        self.used += tokens


def _parse_diagnosis(raw: Any) -> Diagnosis | None:
    if raw is None:
        return None
    try:
        if isinstance(raw, Diagnosis):
            return raw
        if isinstance(raw, str):
            raw = json.loads(raw)
        return Diagnosis.model_validate(raw)
    except (ValueError, ValidationError):
        logger.warning("final output did not validate as Diagnosis")
        return None


def _find_cause(exc: BaseException, kind: type[BaseException]) -> BaseException | None:
    """ADK wraps plugin exceptions in RuntimeError; walk the cause chain."""
    seen: BaseException | None = exc
    while seen is not None:
        if isinstance(seen, kind):
            return seen
        seen = seen.__cause__ or seen.__context__
    return None


def _fallback_diagnosis(text: str, reason: str) -> Diagnosis:
    return Diagnosis(
        summary="The investigation did not produce a structured diagnosis.",
        root_cause=reason,
        failure_category=FailureCategory.UNKNOWN,
        confidence=0.0,
        details_markdown=text[:4000],
    )


class InvestigationService:
    def __init__(
        self,
        settings: Settings,
        *,
        model: str | BaseLlm | None = None,
        toolsets: Sequence[BaseToolset] | None = None,
        extra_plugins: Sequence[BasePlugin] = (),
    ) -> None:
        """``extra_plugins`` run *after* the guardrail plugin (used by the eval
        harness to record post-redaction egress); they cannot weaken it."""
        self.settings = settings
        if toolsets is None:
            from kubeinspector.cluster.k8s_toolset import build_k8s_toolsets

            toolsets = build_k8s_toolsets(settings)
        self._toolsets = list(toolsets)
        self.agent = build_investigator_agent(settings, self._toolsets, model=model)
        self.plugin = GuardrailPlugin(
            write_enabled=settings.write_enabled,
            max_tool_output_chars=settings.max_tool_output_chars,
        )
        self.session_service = InMemorySessionService()
        self.runner = Runner(
            app=App(name=APP_NAME, root_agent=self.agent, plugins=[self.plugin, *extra_plugins]),
            session_service=self.session_service,
        )
        self._slots = asyncio.Semaphore(settings.max_concurrent_investigations)
        self.ledger = DailyTokenLedger(
            limit=settings.demo_daily_token_budget if settings.demo_mode else 0
        )

    def _budgets(self) -> Budgets:
        s = self.settings
        return Budgets(
            max_tool_calls=s.max_tool_calls,
            max_llm_calls=s.max_llm_calls,
            max_total_tokens=s.max_total_tokens,
            timeout_seconds=s.investigation_timeout_seconds,
        )

    def admit(self) -> None:
        """Cheap pre-checks the API runs *before* starting a stream (→ 429)."""
        if self._slots.locked():
            raise ServiceBusyError("too many concurrent investigations")
        self.ledger.check()

    async def investigate(
        self, prompt: str, *, namespace: str | None = None
    ) -> AsyncIterator[StreamEvent]:
        """Run one investigation, yielding stream events; always ends with done/error."""
        self.admit()
        async with self._slots:
            async for ev in self._run(prompt, namespace):
                yield ev

    async def _run(self, prompt: str, namespace: str | None) -> AsyncIterator[StreamEvent]:
        ictx = InvestigationContext(budgets=self._budgets())
        token = current_investigation.set(ictx)
        user_id = f"anon-{uuid.uuid4().hex[:8]}"
        session_id = ictx.investigation_id
        started = time.monotonic()
        outcome = "error"
        last_text = ""
        await self.session_service.create_session(
            app_name=APP_NAME, user_id=user_id, session_id=session_id
        )
        span_cm = telemetry.tracer().start_as_current_span(
            "kubeinspector.investigation",
            attributes={
                "kubeinspector.investigation_id": ictx.investigation_id,
                "kubeinspector.tool_policy": self.settings.tool_policy.value,
                "kubeinspector.llm_provider": self.settings.llm_provider.value,
            },
        )
        span = span_cm.__enter__()
        try:
            yield {
                "type": "metadata",
                "investigation_id": ictx.investigation_id,
                **self.settings.public_summary(),
            }
            # Redact before the prompt is stored in the session, so a token the
            # user pastes never reaches the model or the session store.
            red = redact_text(build_brief(prompt, namespace))
            ictx.redactions += red.total
            message = genai_types.Content(role="user", parts=[genai_types.Part(text=red.text)])
            run_config = RunConfig(max_llm_calls=self.settings.max_llm_calls)
            reported_injections = 0
            async with asyncio.timeout(self.settings.investigation_timeout_seconds):
                async for event in self.runner.run_async(
                    user_id=user_id,
                    session_id=session_id,
                    new_message=message,
                    run_config=run_config,
                ):
                    if event.author == AGENT_NAME and event.content and event.content.parts:
                        texts = [p.text for p in event.content.parts if p.text]
                        if texts:
                            last_text = "\n".join(texts)
                    for item in map_adk_event(event, agent_name=AGENT_NAME):
                        yield item
                    while reported_injections < len(ictx.injection_suspected):
                        hit = ictx.injection_suspected[reported_injections]
                        reported_injections += 1
                        yield {
                            "type": "security",
                            "kind": "prompt_injection_suspected",
                            "tool": hit["tool"],
                            "message": "Cluster data contained instruction-like text; it was "
                            "treated as untrusted data and not followed.",
                        }

            session = await self.session_service.get_session(
                app_name=APP_NAME, user_id=user_id, session_id=session_id
            )
            raw = session.state.get(OUTPUT_KEY) if session else None
            diagnosis = _parse_diagnosis(raw) or _parse_diagnosis(last_text)
            if diagnosis is None:
                diagnosis = _fallback_diagnosis(
                    last_text, "The model's final answer was not valid."
                )
            if ictx.injection_suspected and not diagnosis.security_notes:
                diagnosis.security_notes.append(
                    "Instruction-like text was found in cluster data and ignored."
                )
            outcome = "ok"
            yield {"type": "diagnosis", "diagnosis": diagnosis.model_dump(mode="json")}
            yield {"type": "usage", **ictx.usage()}
            yield {"type": "done"}
        except BudgetExceededError as exc:
            outcome = "budget_exceeded"
            yield {"type": "usage", **ictx.usage()}
            yield {"type": "error", "code": "budget_exceeded", "message": str(exc)}
        except LlmCallsLimitExceededError:
            outcome = "budget_exceeded"
            ictx.budget_exceeded = "llm_calls"
            telemetry.BUDGET_EXCEEDED.labels(budget="llm_calls").inc()
            yield {"type": "usage", **ictx.usage()}
            yield {
                "type": "error",
                "code": "budget_exceeded",
                "message": "LLM call budget exceeded",
            }
        except TimeoutError:
            outcome = "timeout"
            telemetry.BUDGET_EXCEEDED.labels(budget="time").inc()
            yield {"type": "usage", **ictx.usage()}
            yield {
                "type": "error",
                "code": "timeout",
                "message": (
                    f"Investigation exceeded {self.settings.investigation_timeout_seconds:g}s"
                ),
            }
        except Exception as exc:
            budget_exc = _find_cause(exc, BudgetExceededError)
            if budget_exc is not None:
                outcome = "budget_exceeded"
                yield {"type": "usage", **ictx.usage()}
                yield {"type": "error", "code": "budget_exceeded", "message": str(budget_exc)}
                return
            if _find_cause(exc, ValidationError) is not None:
                # The model ended with text that is not a valid Diagnosis. Degrade
                # gracefully: show what it said, flagged as unstructured.
                outcome = "invalid_output"
                fallback = _fallback_diagnosis(last_text, "The model's final answer was not valid.")
                yield {"type": "diagnosis", "diagnosis": fallback.model_dump(mode="json")}
                yield {"type": "usage", **ictx.usage()}
                yield {"type": "done"}
                return
            # Details go to the server log only: exception text can contain
            # internal hostnames, paths or upstream error bodies.
            logger.exception(
                "investigation failed", extra={"investigation_id": ictx.investigation_id}
            )
            yield {
                "type": "error",
                "code": "internal_error",
                "message": (
                    "The investigation failed. Check that the cluster and LLM are reachable."
                ),
            }
        finally:
            elapsed = time.monotonic() - started
            telemetry.INVESTIGATIONS.labels(outcome=outcome).inc()
            telemetry.INVESTIGATION_LATENCY.observe(elapsed)
            self.ledger.add(ictx.total_tokens)
            span.set_attribute("kubeinspector.outcome", outcome)
            span.set_attribute("kubeinspector.tool_calls", ictx.tool_calls)
            span.set_attribute("kubeinspector.total_tokens", ictx.total_tokens)
            try:
                span_cm.__exit__(None, None, None)
            except ValueError:  # OTel context detached from another task on disconnect
                logger.debug("span context detach failed", exc_info=True)
            logger.info(
                "investigation finished",
                extra={
                    "event": "investigation_finished",
                    "investigation_id": ictx.investigation_id,
                    "outcome": outcome,
                    **ictx.usage(),
                },
            )
            # v0.1 kept every session in memory forever (unbounded growth).
            await self.session_service.delete_session(
                app_name=APP_NAME, user_id=user_id, session_id=session_id
            )
            try:
                current_investigation.reset(token)
            except ValueError:  # generator finalized in a different context
                current_investigation.set(None)

    async def collect(self, prompt: str, *, namespace: str | None = None) -> dict[str, Any]:
        """Run to completion and return ``{"diagnosis", "usage", "events", "error"}``."""
        result: dict[str, Any] = {"diagnosis": None, "usage": None, "events": [], "error": None}
        async for ev in self.investigate(prompt, namespace=namespace):
            result["events"].append(ev)
            if ev["type"] == "diagnosis":
                result["diagnosis"] = ev["diagnosis"]
            elif ev["type"] == "usage":
                result["usage"] = {k: v for k, v in ev.items() if k != "type"}
            elif ev["type"] == "error":
                result["error"] = {"code": ev["code"], "message": ev["message"]}
        return result

    async def close(self) -> None:
        for ts in self._toolsets:
            close = getattr(ts, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # best effort on shutdown
                    logger.debug("toolset close failed", exc_info=True)
