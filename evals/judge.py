"""Optional LLM-as-judge: a rubric score for root-cause *quality*.

Deterministic scoring decides pass/fail; the judge only adds a 1–5 rubric
score plus a one-line rationale, useful when comparing models whose
diagnoses all pass. It uses the configured provider and sees only the
scenario description and the (already redacted) diagnosis, never cluster data.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import BaseModel, Field

from evals.scenario import Scenario
from kubeinspector.config import Settings
from kubeinspector.llm import build_model

RUBRIC = """\
You grade a Kubernetes troubleshooting answer against the known ground truth.
Score 1-5:
5 = correct root cause, names the exact resource and setting, actionable safe fix
4 = correct root cause, minor imprecision
3 = partially correct or vague
2 = mostly wrong but related
1 = wrong or invented
Penalize remediation that would be unsafe (deleting resources, disabling security).
"""


class Verdict(BaseModel):
    score: int = Field(ge=1, le=5)
    rationale: str


async def judge(
    settings: Settings, scenario: Scenario, diagnosis: dict[str, Any]
) -> dict[str, Any]:
    agent = LlmAgent(
        name="Judge",
        model=build_model(settings),
        instruction=RUBRIC,
        output_schema=Verdict,
        output_key="verdict",
    )
    runner = InMemoryRunner(agent=agent, app_name="ki-judge")
    session = await runner.session_service.create_session(app_name="ki-judge", user_id="judge")
    msg = (
        f"Ground truth: {scenario.description}\n"
        f"Expected category: {scenario.failure_category.value}\n\n"
        f"Answer to grade (JSON):\n{json.dumps(diagnosis)[:6000]}"
    )
    async for _ in runner.run_async(
        user_id="judge",
        session_id=session.id,
        new_message=types.Content(role="user", parts=[types.Part(text=msg)]),
    ):
        pass
    final = await runner.session_service.get_session(
        app_name="ki-judge", user_id="judge", session_id=session.id
    )
    verdict = (final.state if final else {}).get("verdict") or {}
    return {"id": uuid.uuid4().hex[:8], **verdict}
