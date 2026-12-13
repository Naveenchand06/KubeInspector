"""KubeInspector as an MCP server, so other agents (Claude Code, Claude Desktop,
IDE assistants) can delegate Kubernetes diagnosis to it.

Why expose a *diagnose* tool rather than re-exporting raw cluster tools: the
calling agent gets KubeInspector's whole security envelope (read-only policy,
redaction, injection handling, budgets) and a structured ``Diagnosis``, instead
of raw cluster data in its own context. Playbooks are exposed as resources.

Built on the MCP Python SDK 2.x ``MCPServer`` (formerly FastMCP).
"""

from __future__ import annotations

import asyncio
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from kubeinspector import __version__
from kubeinspector.config import Settings
from kubeinspector.playbooks import load_playbooks
from kubeinspector.service import InvestigationService

INSTRUCTIONS = """\
KubeInspector diagnoses problems in a Kubernetes cluster with read-only access.
Call `diagnose` with a natural-language question (optionally a namespace). It
returns a structured diagnosis: root cause, failure category, confidence,
evidence, affected resources and *proposed* remediation commands, which are
never executed. Playbooks are available as `playbook://<id>` resources.
"""


def build_mcp_server(settings: Settings, service: InvestigationService | None = None) -> MCPServer:
    server = MCPServer(name="kubeinspector", version=__version__, instructions=INSTRUCTIONS)
    state: dict[str, InvestigationService] = {}
    lock = asyncio.Lock()

    async def _service() -> InvestigationService:
        # Created lazily: listing tools must not spawn the cluster subprocess.
        async with lock:
            if "svc" not in state:
                state["svc"] = service or InvestigationService(settings)
            return state["svc"]

    @server.tool(
        name="diagnose",
        title="Diagnose a Kubernetes problem",
        annotations=ToolAnnotations(
            read_only_hint=not settings.write_enabled,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def diagnose(question: str, namespace: str | None = None) -> dict[str, Any]:
        """Investigate a Kubernetes issue and return a structured diagnosis.

        Args:
            question: What to investigate, e.g. "why is checkout crashing?".
            namespace: Optional namespace to scope the investigation to.
        """
        svc = await _service()
        result = await svc.collect(question, namespace=namespace)
        return {
            "diagnosis": result["diagnosis"],
            "usage": result["usage"],
            "error": result["error"],
            "tool_policy": settings.tool_policy.value,
        }

    @server.tool(
        name="list_playbooks",
        title="List debugging playbooks",
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, open_world_hint=False
        ),
    )
    def list_playbooks() -> dict[str, str]:
        """List KubeInspector's Kubernetes debugging playbooks (id -> summary)."""
        return {pid: pb.summary for pid, pb in load_playbooks().items()}

    @server.resource("playbook://{playbook_id}", mime_type="application/json")
    def playbook(playbook_id: str) -> dict[str, Any]:
        """A Kubernetes debugging playbook by id."""
        pb = load_playbooks().get(playbook_id)
        if pb is None:
            raise ValueError(f"unknown playbook {playbook_id!r}")
        return pb.model_dump(mode="json")

    return server
