"""Explicit tool allowlist: layer 2 of the three-layer read-only guarantee.

Layer 1 is Kubernetes RBAC (the Helm chart's ClusterRole has no write verbs,
no ``secrets``, no ``pods/exec``). Layer 3 is the MCP server's own
``read_only`` + ``denied_resources`` config. This module is the layer *we*
own: even if someone points KubeInspector at an MCP server that exposes
write tools, the agent can only call names listed here.

Names were verified against kubernetes-mcp-server v0.2.0 ``tools/list``
(see docs/design-v2.md §3.2). Unknown tools are denied by default, so a new
upstream tool needs a conscious review before the agent can use it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

# Read-only cluster tools the investigator may call.
# Deliberately excluded even though upstream marks them read-only:
#   - configuration_view: returns the kubeconfig (cluster endpoints, users,
#     potentially credentials) — pure exfiltration surface, no diagnostic value.
#   - projects_list: OpenShift-only.
READ_ONLY_CLUSTER_TOOLS: frozenset[str] = frozenset(
    {
        "api_resources_list",
        "events_list",
        "namespaces_list",
        "nodes_log",
        "nodes_stats_summary",
        "nodes_top",
        "pods_get",
        "pods_list",
        "pods_list_in_namespace",
        "pods_log",
        "pods_top",
        "resources_get",
        "resources_list",
    }
)

# Tools that mutate the cluster or run code in it. Only reachable with
# TOOL_POLICY=read-write, and even then each call needs human confirmation.
WRITE_CLUSTER_TOOLS: frozenset[str] = frozenset(
    {
        "pods_exec",
        "pods_run",
        "resources_scale",
        "resources_create_or_update",
    }
)

# Never allowed, in any mode: deletion is not a diagnostic action.
FORBIDDEN_TOOLS: frozenset[str] = frozenset(
    {"pods_delete", "resources_delete", "configuration_view"}
)

# In-process tools (no cluster access).
LOCAL_TOOLS: frozenset[str] = frozenset(
    {"list_debugging_skills", "get_debugging_skill", "set_model_response"}
)

# Resource kinds whose *content* must never be fetched, even read-only.
DENIED_KINDS: frozenset[str] = frozenset({"secret", "secrets"})


@dataclass(frozen=True)
class ToolDecision:
    allowed: bool
    reason: str = ""


def allowed_cluster_tools(write_enabled: bool) -> frozenset[str]:
    """Cluster tool names to expose to the LLM for the given policy."""
    if write_enabled:
        return READ_ONLY_CLUSTER_TOOLS | WRITE_CLUSTER_TOOLS
    return READ_ONLY_CLUSTER_TOOLS


def is_write_tool(name: str) -> bool:
    return name in WRITE_CLUSTER_TOOLS


def check_tool_call(name: str, args: Mapping[str, Any], *, write_enabled: bool) -> ToolDecision:
    """Decide whether a tool call may proceed.

    This runs on every call (ADK ``before_tool_callback``), so it must be
    cheap and must fail closed.
    """
    if name in FORBIDDEN_TOOLS:
        return ToolDecision(False, f"tool '{name}' is forbidden by KubeInspector policy")
    if name in LOCAL_TOOLS:
        return ToolDecision(True)
    if name not in allowed_cluster_tools(write_enabled):
        if name in WRITE_CLUSTER_TOOLS:
            return ToolDecision(
                False,
                f"tool '{name}' modifies the cluster and TOOL_POLICY is read-only; "
                "propose the change as a remediation step instead",
            )
        return ToolDecision(False, f"tool '{name}' is not on the allowlist")
    kind = str(args.get("kind", "")).strip().lower()
    if kind in DENIED_KINDS:
        return ToolDecision(
            False, "reading Secret objects is denied; reason about secret *references* instead"
        )
    return ToolDecision(True)
