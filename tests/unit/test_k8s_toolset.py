"""MCP toolset construction: generated server config, env passthrough, filters."""

from __future__ import annotations

import tomllib
from pathlib import Path

from kubeinspector.cluster.k8s_toolset import (
    build_k8s_toolsets,
    build_mcp_env,
    render_mcp_server_config,
)
from kubeinspector.security.allowlist import READ_ONLY_CLUSTER_TOOLS, WRITE_CLUSTER_TOOLS
from tests.conftest import make_settings

HOST_ENV = {
    "PATH": "/usr/bin",
    "HOME": "/home/app",
    "KUBECONFIG": "/kube/config",
    "KUBERNETES_SERVICE_HOST": "10.0.0.1",
    "KUBERNETES_SERVICE_PORT": "443",
    "GOOGLE_API_KEY": "AIza-should-not-leak",
    "ANTHROPIC_API_KEY": "sk-ant-should-not-leak",
    "LLM_API_KEY": "nope",
    "API_AUTH_TOKEN": "nope",
    "AWS_PROFILE": "eks",
}


def test_env_is_minimal_and_has_no_llm_keys() -> None:
    env = build_mcp_env(make_settings(), HOST_ENV)
    assert set(env) == {
        "PATH",
        "HOME",
        "KUBECONFIG",
        "KUBERNETES_SERVICE_HOST",
        "KUBERNETES_SERVICE_PORT",
    }
    assert not any("leak" in v for v in env.values())


def test_extra_env_is_explicit_opt_in() -> None:
    env = build_mcp_env(make_settings(mcp_k8s_extra_env="AWS_PROFILE"), HOST_ENV)
    assert env["AWS_PROFILE"] == "eks"


def test_read_only_server_config() -> None:
    cfg = tomllib.loads(render_mcp_server_config(make_settings()))
    assert cfg["read_only"] is True
    assert cfg["toolsets"] == ["core"]
    assert "configuration_view" in cfg["disabled_tools"]
    assert {"group": "", "version": "v1", "kind": "Secret"} in cfg["denied_resources"]


def test_read_write_server_config_still_denies_secrets_and_deletes() -> None:
    cfg = tomllib.loads(render_mcp_server_config(make_settings(tool_policy="read-write")))
    assert cfg["read_only"] is False
    assert {"pods_delete", "resources_delete"} <= set(cfg["disabled_tools"])
    assert cfg["denied_resources"][0]["kind"] == "Secret"


def test_toolsets_read_only(tmp_path: Path) -> None:
    toolsets = build_k8s_toolsets(make_settings(), config_dir=str(tmp_path))
    assert len(toolsets) == 1
    assert set(toolsets[0].tool_filter) == READ_ONLY_CLUSTER_TOOLS
    params = toolsets[0]._connection_params
    assert params.timeout == 20.0
    assert "--config" in params.server_params.args
    assert "GOOGLE_API_KEY" not in params.server_params.env
    # The config file is private to the process user.
    cfg = Path(params.server_params.args[params.server_params.args.index("--config") + 1])
    assert oct(cfg.stat().st_mode & 0o777) == "0o600"


def test_toolsets_read_write_require_confirmation(tmp_path: Path) -> None:
    toolsets = build_k8s_toolsets(make_settings(tool_policy="read-write"), config_dir=str(tmp_path))
    assert len(toolsets) == 2
    assert set(toolsets[1].tool_filter) == WRITE_CLUSTER_TOOLS
    assert toolsets[1]._require_confirmation is True


def test_operator_supplied_config_is_respected(tmp_path: Path) -> None:
    s = make_settings(mcp_k8s_args="--config /etc/custom.toml")
    params = build_k8s_toolsets(s, config_dir=str(tmp_path))[0]._connection_params
    assert params.server_params.args == ["--config", "/etc/custom.toml"]


def test_remote_transport(tmp_path: Path) -> None:
    s = make_settings(mcp_k8s_transport="http", mcp_k8s_server_url="http://mcp:8080/mcp")
    ts = build_k8s_toolsets(s, config_dir=str(tmp_path))[0]
    assert ts._connection_params.url == "http://mcp:8080/mcp"
