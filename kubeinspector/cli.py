"""``kubeinspector`` command-line interface.

    kubeinspector ask "why is checkout crashing?" -n shop [--json] [--exit-code]
    kubeinspector serve [--host 0.0.0.0 --port 8080]
    kubeinspector mcp-serve [--transport stdio|streamable-http]
    kubeinspector playbooks [ID]
    kubeinspector config            # effective (non-secret) config + generated MCP server config

Progress goes to stderr and the result to stdout, so ``--json`` output can be
piped into jq or used in CI. ``--exit-code`` returns 3 when a problem was
found, which lets a pipeline gate on it.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import click

from kubeinspector import __version__
from kubeinspector.config import Settings, get_settings

EXIT_OK, EXIT_ERROR, EXIT_ISSUE_FOUND = 0, 2, 3
_NON_ISSUES = {"healthy", "informational", "out_of_scope"}


def _settings_or_exit() -> Settings:
    try:
        return get_settings()
    except Exception as exc:  # pydantic ValidationError: show it, no traceback
        click.echo(f"Invalid configuration:\n{exc}", err=True)
        sys.exit(EXIT_ERROR)


def _setup(settings: Settings, *, quiet_logs: bool = False) -> None:
    from kubeinspector.telemetry import (
        configure_logging,
        configure_tracing,
        disable_span_content_capture,
    )

    disable_span_content_capture()
    configure_logging("WARNING" if quiet_logs else settings.log_level, settings.log_format)
    if settings.otel_enabled:
        configure_tracing(settings.otel_service_name)


def render_diagnosis(d: dict[str, Any]) -> str:
    """Plain-text rendering for terminals."""
    lines = [
        click.style(d["summary"], bold=True),
        "",
        f"Category:   {d['failure_category']}   (confidence {d['confidence']:.0%})",
        f"Root cause: {d['root_cause']}",
    ]
    if d.get("affected_resources"):
        lines += ["", "Affected resources:"]
        lines += [
            f"  - {r['kind']}/{r['name']}"
            + (f" (ns {r['namespace']})" if r.get("namespace") else "")
            for r in d["affected_resources"]
        ]
    if d.get("evidence"):
        lines += ["", "Evidence:"]
        lines += [f"  - [{e['tool']}] {e['observation']}" for e in d["evidence"]]
    if d.get("remediation"):
        lines += ["", "Proposed remediation (NOT executed; review before applying):"]
        for r in d["remediation"]:
            lines.append(f"  - {r['description']} [risk: {r['risk']}]")
            if r.get("command"):
                lines += [f"      {cl}" for cl in r["command"].splitlines()]
    if d.get("details_markdown"):
        lines += ["", d["details_markdown"]]
    if d.get("security_notes"):
        lines += ["", click.style("Security notes:", fg="yellow")]
        lines += [f"  - {n}" for n in d["security_notes"]]
    if d.get("playbooks_used"):
        lines += ["", "Playbooks: " + ", ".join(d["playbooks_used"])]
    return "\n".join(lines)


@click.group()
@click.version_option(__version__, prog_name="kubeinspector")
def main() -> None:
    """KubeInspector: secure, read-only-by-default Kubernetes diagnosis agent."""


@main.command()
@click.argument("question")
@click.option("-n", "--namespace", default=None, help="Namespace to scope the investigation to.")
@click.option("--json", "as_json", is_flag=True, help="Print the full result as JSON.")
@click.option("--exit-code", is_flag=True, help=f"Exit {EXIT_ISSUE_FOUND} if a problem was found.")
def ask(question: str, namespace: str | None, as_json: bool, exit_code: bool) -> None:
    """Investigate QUESTION against the current cluster."""
    settings = _settings_or_exit()
    _setup(settings, quiet_logs=True)
    from kubeinspector.service import InvestigationService

    async def run() -> dict[str, Any]:
        svc = InvestigationService(settings)
        result: dict[str, Any] = {"diagnosis": None, "usage": None, "error": None}
        try:
            async for ev in svc.investigate(question, namespace=namespace):
                kind = ev["type"]
                if kind == "metadata" and settings.write_enabled:
                    click.secho("WARNING: TOOL_POLICY=read-write", fg="red", err=True)
                elif kind == "tool_start":
                    click.secho(
                        f"  → {ev['tool']} {json.dumps(ev.get('args', {}))}", dim=True, err=True
                    )
                elif kind == "tool_end" and not ev.get("ok"):
                    click.secho(
                        f"  ✗ {ev['tool']} ({ev.get('note', 'error')})", fg="yellow", err=True
                    )
                elif kind == "security":
                    click.secho(f"  ! {ev['message']}", fg="yellow", err=True)
                elif kind == "approval_required":
                    click.secho(
                        f"  ? approval required for {ev['tool']}: {ev['args']}", fg="red", err=True
                    )
                elif kind == "diagnosis":
                    result["diagnosis"] = ev["diagnosis"]
                elif kind == "usage":
                    result["usage"] = {k: v for k, v in ev.items() if k != "type"}
                elif kind == "error":
                    result["error"] = {"code": ev["code"], "message": ev["message"]}
        finally:
            await svc.close()
        return result

    result = asyncio.run(run())
    if as_json:
        click.echo(json.dumps(result, indent=2))
    elif result["diagnosis"]:
        click.echo(render_diagnosis(result["diagnosis"]))
    if result["error"]:
        click.secho(f"Error: {result['error']['message']}", fg="red", err=True)
        sys.exit(EXIT_ERROR)
    category = (result["diagnosis"] or {}).get("failure_category", "unknown")
    if exit_code and category not in _NON_ISSUES:
        sys.exit(EXIT_ISSUE_FOUND)


@main.command()
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8080, show_default=True, type=int)
def serve(host: str, port: int) -> None:
    """Run the web UI and HTTP API."""
    import uvicorn

    from kubeinspector.api.app import create_app

    settings = _settings_or_exit()
    _setup(settings)
    uvicorn.run(create_app(settings), host=host, port=port, log_config=None, proxy_headers=False)


@main.command("mcp-serve")
@click.option(
    "--transport",
    type=click.Choice(["stdio", "streamable-http"]),
    default="stdio",
    show_default=True,
)
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8765, show_default=True, type=int)
def mcp_serve(transport: str, host: str, port: int) -> None:
    """Expose KubeInspector itself as an MCP server (tool: diagnose)."""
    from kubeinspector.mcp_server import build_mcp_server

    settings = _settings_or_exit()
    _setup(settings, quiet_logs=transport == "stdio")
    server = build_mcp_server(settings)
    if transport == "stdio":
        server.run("stdio")
    else:
        server.run("streamable-http", host=host, port=port)


@main.command()
@click.argument("playbook_id", required=False)
def playbooks(playbook_id: str | None) -> None:
    """List playbooks, or show one as YAML."""
    import yaml

    from kubeinspector.playbooks import load_playbooks

    pbs = load_playbooks()
    if playbook_id is None:
        for pid, pb in pbs.items():
            click.echo(f"{pid:32} v{pb.version}  {pb.summary}")
        return
    if playbook_id not in pbs:
        raise click.BadParameter(f"unknown playbook; choose from: {', '.join(pbs)}")
    click.echo(yaml.safe_dump(pbs[playbook_id].model_dump(mode="json"), sort_keys=False))


@main.command("config")
def show_config() -> None:
    """Show the effective non-secret config and the generated MCP server config."""
    from kubeinspector.cluster.k8s_toolset import render_mcp_server_config

    settings = _settings_or_exit()
    click.echo(json.dumps(settings.public_summary(), indent=2))
    click.echo("\n# kubernetes-mcp-server config (layer 3 of read-only enforcement)")
    click.echo(render_mcp_server_config(settings))


if __name__ == "__main__":  # pragma: no cover
    main()
