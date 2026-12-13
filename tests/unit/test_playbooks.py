"""Playbook schema test: every YAML file validates and only references read-only tools."""

from __future__ import annotations

from kubeinspector.playbooks import get_debugging_skill, list_debugging_skills, load_playbooks
from kubeinspector.security.allowlist import READ_ONLY_CLUSTER_TOOLS

EXPECTED = {
    "crashloopbackoff",
    "image_pull_error",
    "create_container_config_error",
    "pending_pod",
    "oom_killed",
    "probe_failures",
    "service_no_endpoints",
    "deployment_rollout_stuck",
    "pvc_pending",
    "node_not_ready",
    "init_container_failure",
    "hpa_not_scaling",
    "dns_resolution_failure",
    "network_policy_blocking",
    "certificate_expiry",
}


def test_all_playbooks_load_and_validate() -> None:
    assert set(load_playbooks()) == EXPECTED


def test_playbooks_only_reference_read_only_tools() -> None:
    for pb in load_playbooks().values():
        for step in pb.diagnostic_steps:
            assert step.tool in READ_ONLY_CLUSTER_TOOLS, f"{pb.id} uses {step.tool}"


def test_list_and_get() -> None:
    listing = list_debugging_skills()
    assert listing["oom_killed"].startswith("Container terminated")
    pb = get_debugging_skill("OOM-Killed")  # normalization
    assert pb["id"] == "oom_killed"
    assert pb["failure_category"] == "oom_killed"


def test_unknown_topic() -> None:
    res = get_debugging_skill("nope")
    assert "error" in res and "crashloopbackoff" in res["available_topics"]
