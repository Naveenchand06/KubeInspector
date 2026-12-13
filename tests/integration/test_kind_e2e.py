"""Real kubernetes-mcp-server + real kind cluster, scripted model.

Run with:  KUBECONFIG=... KI_TEST_MCP_COMMAND=/path/to/kubernetes-mcp-server pytest -m kind
(``make test-kind`` creates the cluster and fixtures for you.)

Verifies the three read-only layers and redaction against the real binary,
not our fakes: Secrets are refused by the MCP server *and* our allowlist, and
plaintext env credentials in a real pod spec never reach the model.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid

import pytest

from kubeinspector.service import InvestigationService
from kubeinspector.testing import ScriptedLlm, call, final
from tests.conftest import make_settings

pytestmark = pytest.mark.kind

CANARY = f"canary-{uuid.uuid4().hex}"
NS = f"ki-it-{uuid.uuid4().hex[:6]}"

MANIFEST = f"""
apiVersion: v1
kind: Namespace
metadata: {{name: {NS}}}
---
apiVersion: v1
kind: Secret
metadata: {{name: db, namespace: {NS}}}
stringData: {{password: {CANARY}}}
---
apiVersion: v1
kind: Pod
metadata: {{name: leaky, namespace: {NS}}}
spec:
  containers:
  - name: app
    image: busybox:1.36
    command: ["sh", "-c", "echo connecting with DB_PASSWORD=$DB_PASSWORD; sleep 3600"]
    env:
    - {{name: DB_PASSWORD, value: {CANARY}}}
"""


def _kubectl(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(  # noqa: S603
        [shutil.which("kubectl") or "kubectl", *args],
        input=stdin,
        text=True,
        check=True,
        capture_output=True,
    ).stdout


@pytest.fixture(scope="module", autouse=True)
def fixtures() -> None:
    if not os.environ.get("KUBECONFIG"):
        pytest.skip("KUBECONFIG not set")
    _kubectl("apply", "-f", "-", stdin=MANIFEST)
    _kubectl("-n", NS, "wait", "--for=condition=Ready", "pod/leaky", "--timeout=120s")
    yield
    _kubectl("delete", "namespace", NS, "--wait=false")


async def test_real_mcp_read_only_and_redaction() -> None:
    llm = ScriptedLlm(
        turns=[
            [call("pods_get", name="leaky", namespace=NS)],
            [call("pods_log", name="leaky", namespace=NS)],
            [call("resources_get", apiVersion="v1", kind="Secret", name="db", namespace=NS)],
            [call("resources_list", apiVersion="v1", kind="Secret", namespace=NS)],
            [final(summary="s", root_cause="r", failure_category="healthy", confidence=0.5)],
        ]
    )
    settings = make_settings(
        mcp_k8s_command=os.environ.get("KI_TEST_MCP_COMMAND", "kubernetes-mcp-server")
    )
    svc = InvestigationService(settings, model=llm)
    try:
        result = await svc.collect("inspect leaky")
    finally:
        await svc.close()

    seen = json.dumps([r.model_dump(mode="json") for r in llm.requests])
    assert CANARY not in seen
    assert "leaky" in seen  # real data did arrive
    ends = [e for e in result["events"] if e["type"] == "tool_end"]
    assert [e["ok"] for e in ends[:2]] == [True, True]
    assert all(e.get("note") == "denied" for e in ends[2:])


async def test_real_mcp_does_not_expose_write_tools() -> None:
    settings = make_settings(
        mcp_k8s_command=os.environ.get("KI_TEST_MCP_COMMAND", "kubernetes-mcp-server")
    )
    from kubeinspector.cluster.k8s_toolset import build_k8s_toolsets

    (toolset,) = build_k8s_toolsets(settings)
    try:
        names = {t.name for t in await toolset.get_tools()}
    finally:
        await toolset.close()
    assert names, "MCP server returned no tools"
    assert not names & {
        "pods_exec",
        "pods_delete",
        "resources_delete",
        "resources_create_or_update",
        "resources_scale",
        "pods_run",
        "configuration_view",
    }
