"""CLI and MCP-server adapters over InvestigationService."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from click.testing import CliRunner

from kubeinspector import cli
from kubeinspector.mcp_server import build_mcp_server
from tests.conftest import make_settings

DIAG = {
    "summary": "Image tag does not exist",
    "root_cause": "Deployment checkout uses image tag 9.9.9 which is not in the registry.",
    "failure_category": "image_pull",
    "confidence": 0.9,
    "evidence": [
        {"tool": "pods_get", "resource": "Pod/checkout-1", "observation": "manifest unknown"}
    ],
    "affected_resources": [{"kind": "Deployment", "name": "checkout", "namespace": "shop"}],
    "remediation": [
        {
            "description": "Fix tag",
            "command": "kubectl -n shop set image deploy/checkout app=x:1.0",
            "risk": "low",
        }
    ],
    "playbooks_used": ["image_pull_error"],
    "details_markdown": "",
    "security_notes": [],
}


class FakeService:
    def __init__(self, *_: Any, **__: Any) -> None:
        pass

    async def investigate(
        self, prompt: str, *, namespace: str | None = None
    ) -> AsyncIterator[dict[str, Any]]:
        yield {"type": "metadata"}
        yield {"type": "tool_start", "tool": "pods_get", "args": {"name": "checkout-1"}}
        yield {"type": "diagnosis", "diagnosis": DIAG}
        yield {"type": "usage", "tool_calls": 1}
        yield {"type": "done"}

    async def collect(self, prompt: str, *, namespace: str | None = None) -> dict[str, Any]:
        return {"diagnosis": DIAG, "usage": {"tool_calls": 1}, "error": None, "events": []}

    async def close(self) -> None:
        pass


@pytest.fixture
def patched(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("kubeinspector.service.InvestigationService", FakeService)
    monkeypatch.setattr(cli, "get_settings", lambda: make_settings())


def test_ask_text(patched: None) -> None:
    r = CliRunner().invoke(cli.main, ["ask", "why is checkout down?", "-n", "shop"])
    assert r.exit_code == 0, r.output
    assert "Image tag does not exist" in r.stdout
    assert "NOT executed" in r.stdout
    assert "kubectl -n shop set image" in r.stdout


def test_ask_json_and_exit_code(patched: None) -> None:
    r = CliRunner().invoke(cli.main, ["ask", "x", "--json", "--exit-code"])
    assert r.exit_code == cli.EXIT_ISSUE_FOUND
    assert json.loads(r.stdout)["diagnosis"]["failure_category"] == "image_pull"


def test_playbooks_and_config_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: make_settings())
    runner = CliRunner()
    assert "oom_killed" in runner.invoke(cli.main, ["playbooks"]).stdout
    assert (
        "failure_category: image_pull"
        in runner.invoke(cli.main, ["playbooks", "image_pull_error"]).stdout
    )
    out = runner.invoke(cli.main, ["config"]).stdout
    assert "read_only = true" in out and '"tool_policy": "read-only"' in out


def test_invalid_config_exits_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOOL_POLICY", "yolo")
    cli.get_settings.cache_clear()
    r = CliRunner().invoke(cli.main, ["config"])
    cli.get_settings.cache_clear()
    assert r.exit_code == cli.EXIT_ERROR
    assert "Invalid configuration" in r.output


async def test_mcp_server_tools_and_resources() -> None:
    server = build_mcp_server(make_settings(), service=FakeService())  # type: ignore[arg-type]
    tools = {t.name: t for t in await server.list_tools()}
    assert set(tools) == {"diagnose", "list_playbooks"}
    assert tools["diagnose"].annotations.read_only_hint is True
    assert tools["diagnose"].annotations.destructive_hint is False
    result = await server.call_tool("diagnose", {"question": "why?", "namespace": "shop"})
    blob = json.dumps(
        result, default=lambda o: o.model_dump() if hasattr(o, "model_dump") else str(o)
    )
    assert "image_pull" in blob
    templates = await server.list_resource_templates()
    assert any("playbook://" in t.uri_template for t in templates)
    contents = await server.read_resource("playbook://oom_killed")
    assert "OOMKilled" in json.dumps(
        [c.model_dump() if hasattr(c, "model_dump") else str(c) for c in contents]
    )
