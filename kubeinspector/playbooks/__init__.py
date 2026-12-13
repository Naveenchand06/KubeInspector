"""Kubernetes debugging playbooks ("skills"), loaded from versioned YAML files.

Why YAML files instead of a Python dict (v0.1): playbooks are domain content,
not code. As files they get a schema (validated in tests), a ``version`` field,
reviewable diffs, and they can be served verbatim as MCP resources.

The two plain-function ADK tools below let the investigator pull a playbook
into context only once it has seen a matching symptom, instead of every
failure mode living in the system prompt.
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

import yaml
from pydantic import BaseModel, Field, field_validator

from kubeinspector.schemas import FailureCategory


class PlaybookStep(BaseModel):
    tool: str = Field(description="Read-only MCP tool to call.")
    action: str = Field(description="What to look for in its output.")


class Playbook(BaseModel):
    id: str
    version: int = Field(ge=1)
    title: str
    failure_category: FailureCategory
    summary: str
    symptoms: list[str] = Field(min_length=1)
    likely_causes: list[str] = Field(min_length=1)
    diagnostic_steps: list[PlaybookStep] = Field(min_length=1)
    resolution_hints: list[str] = Field(min_length=1)

    @field_validator("id")
    @classmethod
    def _id_format(cls, v: str) -> str:
        if not v.replace("_", "").isalnum() or v.lower() != v:
            raise ValueError("playbook id must be lower_snake_case")
        return v


@lru_cache(maxsize=1)
def load_playbooks() -> dict[str, Playbook]:
    """Load and validate every ``data/*.yaml`` playbook (cached)."""
    out: dict[str, Playbook] = {}
    for entry in sorted(resources.files(__package__).joinpath("data").iterdir(), key=str):
        if not entry.name.endswith(".yaml"):
            continue
        pb = Playbook.model_validate(yaml.safe_load(entry.read_text(encoding="utf-8")))
        if pb.id in out:
            raise ValueError(f"duplicate playbook id {pb.id!r}")
        out[pb.id] = pb
    return out


def _normalize(topic: str) -> str:
    return topic.strip().lower().replace(" ", "_").replace("-", "_")


def list_debugging_skills() -> dict[str, str]:
    """List the available Kubernetes debugging playbooks.

    Call this when you have observed a concrete symptom (a pod phase, a
    container waiting/terminated reason, or a Warning event) and are not sure
    which playbook applies.

    Returns:
        Mapping of playbook id to a one-line summary.
    """
    return {pid: pb.summary for pid, pb in load_playbooks().items()}


def get_debugging_skill(topic: str) -> dict[str, object]:
    """Retrieve the debugging playbook for a known failure pattern.

    Args:
        topic: A playbook id returned by list_debugging_skills
            (e.g. "crashloopbackoff", "image_pull_error", "pending_pod").

    Returns:
        The playbook (symptoms, likely causes, which read-only tools to call and
        what to look for, resolution hints), or an "error" with valid ids.
    """
    playbooks = load_playbooks()
    pb = playbooks.get(_normalize(topic))
    if pb is None:
        return {"error": f"Unknown topic '{topic}'.", "available_topics": sorted(playbooks)}
    return pb.model_dump(mode="json")


TOOLS = [list_debugging_skills, get_debugging_skill]
