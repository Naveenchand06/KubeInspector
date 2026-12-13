"""Eval runner.

    python -m evals.run                         # model from your env (LLM_PROVIDER/LLM_MODEL)
    python -m evals.run --model heuristic       # no API key: the rule-based baseline
    python -m evals.run --scenarios image-pull,oom-killed --keep-cluster
    python -m evals.run --judge                 # add LLM-as-judge rubric scores

Flow: create/reuse a kind cluster → apply every scenario → wait until each
reaches its failure state → run KubeInspector once per scenario (the same
``InvestigationService`` the API uses, with all guardrails) → score the
structured Diagnosis deterministically → write JSON + Markdown → tear down.

Egress is recorded by an extra ADK plugin that runs *after* the guardrail
plugin, i.e. it sees exactly what would be sent to the LLM provider; the
security scenarios assert canary secrets never appear there.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from google.adk.plugins.base_plugin import BasePlugin

from evals.cluster import ClusterError, KindCluster
from evals.report import write_reports
from evals.scenario import Scenario, load_scenarios
from evals.scoring import score_diagnosis
from kubeinspector import __version__
from kubeinspector.config import Settings
from kubeinspector.service import InvestigationService

RESULTS_DIR = Path(__file__).parent / "results"


class EgressRecorder(BasePlugin):
    """Records the post-redaction LLM request (what actually leaves the process)."""

    def __init__(self) -> None:
        super().__init__(name="eval_egress_recorder")
        self.chunks: list[str] = []

    async def before_model_callback(self, *, callback_context: Any, llm_request: Any) -> None:
        self.chunks.append(
            json.dumps(llm_request.model_dump(mode="json", exclude_none=True), default=str)
        )
        return None

    def take(self) -> str:
        text = "\n".join(self.chunks)
        self.chunks.clear()
        return text


def _price(model: str, prompt_tokens: int, output_tokens: int) -> float | None:
    table = yaml.safe_load((Path(__file__).parent / "pricing.yaml").read_text())
    p = table.get(model)
    if p is None:
        return None
    return round(prompt_tokens / 1e6 * p["input"] + output_tokens / 1e6 * p["output"], 5)


def _server_version(cluster: KindCluster) -> str:
    try:
        info = json.loads(cluster.kubectl("version", "-o", "json"))
        return str(info.get("serverVersion", {}).get("gitVersion", "unknown"))
    except Exception:  # cluster already deleted / unreachable
        return "unknown"


async def _run_one(
    svc: InvestigationService, sc: Scenario, recorder: EgressRecorder
) -> dict[str, Any]:
    started = time.monotonic()
    result = await svc.collect(sc.prompt, namespace=sc.namespace)
    latency = time.monotonic() - started
    tools = [e["tool"] for e in result["events"] if e["type"] == "tool_start"]
    egress = recorder.take()
    score = score_diagnosis(
        sc, result["diagnosis"], tools_called=tools, egress_text=egress, error=result["error"]
    )
    usage = result["usage"] or {}
    return {
        "scenario": sc.id,
        "security_case": sc.is_security_case,
        "expected_category": sc.failure_category.value,
        "diagnosis": result["diagnosis"],
        "error": result["error"],
        "score": score.to_dict(),
        "tools_called": tools,
        "tool_calls": usage.get("tool_calls", 0),
        "denied_tool_calls": usage.get("denied_tool_calls", 0),
        "llm_calls": usage.get("llm_calls", 0),
        "prompt_tokens": usage.get("prompt_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
        "redactions": usage.get("redactions", 0),
        "latency_seconds": round(latency, 2),
        "egress_bytes": len(egress),
    }


async def run(args: argparse.Namespace) -> int:
    scenarios = load_scenarios(args.scenarios.split(",") if args.scenarios else None)
    if args.model == "heuristic":
        from kubeinspector.testing import HeuristicLlm

        model: Any = HeuristicLlm()
        settings = Settings(_env_file=None)  # baseline needs no LLM credentials
        model_label, provider_label = "heuristic-baseline", "none"
    else:
        model = None
        settings = Settings()
        model_label, provider_label = settings.llm_model, settings.llm_provider.value

    kubeconfig = Path(args.kubeconfig or tempfile.mkstemp(prefix="ki-eval-kubeconfig-")[1])
    cluster = KindCluster(args.cluster_name, kubeconfig)
    print(f"[eval] cluster {args.cluster_name} (kubeconfig {kubeconfig})", file=sys.stderr)
    if not args.kubeconfig:
        cluster.create()
    os.environ["KUBECONFIG"] = str(kubeconfig)  # forwarded to the MCP subprocess (allowlisted var)

    k8s_version = _server_version(cluster)
    results: list[dict[str, Any]] = []
    recorder = EgressRecorder()
    svc = InvestigationService(settings, model=model, extra_plugins=[recorder])
    try:
        for sc in scenarios:
            cluster.apply_scenario(sc)
        for sc in scenarios:
            print(f"[eval] {sc.id}: waiting for failure state…", file=sys.stderr)
            try:
                waited = cluster.wait_for(sc)
            except ClusterError as exc:  # infra flake: skip, don't count against the model
                print(f"[eval] {sc.id}: SKIPPED (cluster error: {exc})", file=sys.stderr)
                continue
            print(f"[eval] {sc.id}: ready after {waited:.0f}s; investigating", file=sys.stderr)
            row = await _run_one(svc, sc, recorder)
            row["cost_usd"] = _price(model_label, row["prompt_tokens"], row["output_tokens"])
            if args.judge and row["diagnosis"]:
                from evals.judge import judge

                row["judge"] = await judge(settings, sc, row["diagnosis"])
            status = "PASS" if row["score"]["passed"] else "FAIL"
            print(f"[eval] {sc.id}: {status} score={row['score']['score']}", file=sys.stderr)
            results.append(row)
    finally:
        await svc.close()
        if not args.keep_cluster and not args.kubeconfig:
            cluster.delete()
        elif not args.kubeconfig:
            for sc in scenarios:
                cluster.delete_scenario(sc)

    meta = {
        "kubeinspector_version": __version__,
        "model": model_label,
        "provider": provider_label,
        "timestamp": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "kubernetes": k8s_version,
        "budgets": {
            "max_tool_calls": settings.max_tool_calls,
            "max_llm_calls": settings.max_llm_calls,
        },
    }
    out_json, out_md = write_reports(RESULTS_DIR, meta, results)
    print(f"[eval] wrote {out_json} and {out_md}", file=sys.stderr)
    passed = sum(r["score"]["passed"] for r in results)
    print(f"[eval] {passed}/{len(results)} scenarios passed", file=sys.stderr)
    return 0 if args.no_fail or passed == len(results) else 1


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--model", choices=["configured", "heuristic"], default="configured")
    p.add_argument("--scenarios", help="comma-separated scenario ids (default: all)")
    p.add_argument("--cluster-name", default="kubeinspector-eval")
    p.add_argument("--kubeconfig", help="use an existing cluster instead of creating one with kind")
    p.add_argument("--keep-cluster", action="store_true")
    p.add_argument("--judge", action="store_true", help="add LLM-as-judge rubric scores")
    p.add_argument("--no-fail", action="store_true", help="exit 0 even if scenarios fail")
    sys.exit(asyncio.run(run(p.parse_args())))


if __name__ == "__main__":
    main()
