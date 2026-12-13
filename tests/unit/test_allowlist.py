"""Layer 2 of read-only enforcement: the in-process allowlist."""

from __future__ import annotations

import pytest

from kubeinspector.security.allowlist import (
    FORBIDDEN_TOOLS,
    READ_ONLY_CLUSTER_TOOLS,
    WRITE_CLUSTER_TOOLS,
    allowed_cluster_tools,
    check_tool_call,
)


@pytest.mark.parametrize("tool", sorted(READ_ONLY_CLUSTER_TOOLS))
def test_read_tools_allowed_by_default(tool: str) -> None:
    assert check_tool_call(tool, {}, write_enabled=False).allowed


@pytest.mark.parametrize("tool", sorted(WRITE_CLUSTER_TOOLS))
def test_write_tools_denied_in_read_only(tool: str) -> None:
    decision = check_tool_call(tool, {}, write_enabled=False)
    assert not decision.allowed
    assert "read-only" in decision.reason


@pytest.mark.parametrize("tool", sorted(WRITE_CLUSTER_TOOLS))
def test_write_tools_allowed_only_with_opt_in(tool: str) -> None:
    assert check_tool_call(tool, {}, write_enabled=True).allowed


@pytest.mark.parametrize("tool", sorted(FORBIDDEN_TOOLS))
@pytest.mark.parametrize("write_enabled", [False, True])
def test_forbidden_tools_never_allowed(tool: str, write_enabled: bool) -> None:
    assert not check_tool_call(tool, {}, write_enabled=write_enabled).allowed


def test_unknown_tools_fail_closed() -> None:
    assert not check_tool_call("helm_install", {}, write_enabled=True).allowed


@pytest.mark.parametrize("kind", ["Secret", "secret", " SECRET ", "secrets"])
@pytest.mark.parametrize("tool", ["resources_get", "resources_list"])
def test_secret_kind_denied_even_for_read_tools(tool: str, kind: str) -> None:
    decision = check_tool_call(tool, {"apiVersion": "v1", "kind": kind}, write_enabled=True)
    assert not decision.allowed


def test_configmap_allowed() -> None:
    assert check_tool_call("resources_get", {"kind": "ConfigMap"}, write_enabled=False).allowed


def test_sets_are_disjoint() -> None:
    assert not (READ_ONLY_CLUSTER_TOOLS & WRITE_CLUSTER_TOOLS)
    assert not (READ_ONLY_CLUSTER_TOOLS & FORBIDDEN_TOOLS)
    assert not (WRITE_CLUSTER_TOOLS & FORBIDDEN_TOOLS)
    assert "configuration_view" not in allowed_cluster_tools(True)
