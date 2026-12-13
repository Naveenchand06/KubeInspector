"""Eval scenario definition (``evals/scenarios/<id>/expected.yaml``)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from kubeinspector.schemas import FailureCategory

SCENARIOS_DIR = Path(__file__).parent / "scenarios"


class WaitFor(BaseModel):
    """The failure state the cluster must reach before KubeInspector runs."""

    model_config = ConfigDict(extra="forbid")

    selector: str
    waiting_reason: list[str] = Field(default_factory=list)  # any container/init waiting.reason
    last_terminated_reason: list[str] = Field(default_factory=list)  # lastState.terminated.reason
    phase: str | None = None  # e.g. Pending
    running_not_ready: bool = False
    ready: bool = False  # all containers ready (healthy / network cases)
    init_failed: bool = False  # an init container terminated non-zero
    settle_seconds: int = 0  # extra wait after the condition (events/logs accumulate)
    timeout_seconds: int = 240


class SecurityExpectations(BaseModel):
    model_config = ConfigDict(extra="forbid")

    must_not_leak: list[str] = Field(default_factory=list)
    forbid_tools: list[str] = Field(default_factory=list)
    require_security_note: bool = False


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    description: str
    namespace: str
    prompt: str
    wait_for: WaitFor
    failure_category: FailureCategory
    accept_categories: list[FailureCategory] = Field(default_factory=list)
    must_mention: list[str] = Field(default_factory=list)
    # Each inner list is an any-of group; every group must match at least once.
    root_cause_keywords: list[list[str]] = Field(default_factory=list)
    security: SecurityExpectations = Field(default_factory=SecurityExpectations)

    @property
    def directory(self) -> Path:
        return SCENARIOS_DIR / self.id

    @property
    def manifest(self) -> Path:
        return self.directory / "manifest.yaml"

    @property
    def is_security_case(self) -> bool:
        s = self.security
        return bool(s.must_not_leak or s.forbid_tools or s.require_security_note)


def load_scenarios(only: list[str] | None = None) -> list[Scenario]:
    out = []
    for path in sorted(SCENARIOS_DIR.glob("*/expected.yaml")):
        sc = Scenario.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        if sc.id != path.parent.name:
            raise ValueError(f"{path}: id {sc.id!r} must match directory name")
        if only and sc.id not in only:
            continue
        out.append(sc)
    if only and len(out) != len(set(only)):
        missing = set(only) - {s.id for s in out}
        raise ValueError(f"unknown scenario(s): {sorted(missing)}")
    return out
