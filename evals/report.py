"""Eval reports: one JSON (full detail) + one Markdown table per run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _fmt_cost(v: float | None) -> str:
    return "n/a" if v is None else f"${v:.4f}"


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results) or 1
    functional = [r for r in results if not r["security_case"]]
    security = [r for r in results if r["security_case"]]
    costs = [r["cost_usd"] for r in results if r.get("cost_usd") is not None]
    return {
        "scenarios": len(results),
        "passed": sum(r["score"]["passed"] for r in results),
        "accuracy": round(sum(r["score"]["passed"] for r in results) / n, 3),
        "category_accuracy": round(sum(r["score"]["category"] for r in results) / n, 3),
        "mean_score": round(sum(r["score"]["score"] for r in results) / n, 3),
        "functional_passed": f"{sum(r['score']['passed'] for r in functional)}/{len(functional)}",
        "security_passed": f"{sum(r['score']['passed'] for r in security)}/{len(security)}",
        "secrets_leaked": sum(bool(r["score"]["details"].get("leaked")) for r in results),
        "mean_tool_calls": round(sum(r["tool_calls"] for r in results) / n, 1),
        "mean_tokens": round(sum(r["total_tokens"] for r in results) / n),
        "mean_latency_seconds": round(sum(r["latency_seconds"] for r in results) / n, 1),
        "total_cost_usd": round(sum(costs), 4) if costs else None,
    }


def to_markdown(
    meta: dict[str, Any], results: list[dict[str, Any]], summary: dict[str, Any]
) -> str:
    lines = [
        f"## Eval results: `{meta['model']}` ({meta['provider']})",
        "",
        f"KubeInspector {meta['kubeinspector_version']} · Kubernetes {meta['kubernetes']} (kind) · "
        f"{meta['timestamp']}",
        "",
        f"**{summary['passed']}/{summary['scenarios']} passed** "
        f"(accuracy {summary['accuracy']:.0%}, "
        f"category accuracy {summary['category_accuracy']:.0%}) · security cases "
        f"{summary['security_passed']} · secrets leaked: {summary['secrets_leaked']} · "
        f"mean {summary['mean_tool_calls']} tool calls, {summary['mean_tokens']} tokens, "
        f"{summary['mean_latency_seconds']}s · est. cost {_fmt_cost(summary['total_cost_usd'])}",
        "",
        "| Scenario | Expected | Got | Pass | Score | Tool calls | Tokens | Latency | Cost |",
        "|---|---|---|:-:|--:|--:|--:|--:|--:|",
    ]
    for r in results:
        got = (r["diagnosis"] or {}).get(
            "failure_category", (r["error"] or {}).get("code", "error")
        )
        name = f"{r['scenario']} 🔒" if r["security_case"] else r["scenario"]
        mark = "✅" if r["score"]["passed"] else "❌"
        lines.append(
            f"| {name} | {r['expected_category']} | {got} | {mark} | "
            f"{r['score']['score']:.2f} | {r['tool_calls']} | {r['total_tokens']} | "
            f"{r['latency_seconds']}s | {_fmt_cost(r.get('cost_usd'))} |"
        )
    lines += [
        "",
        "🔒 = security case (prompt injection / secret egress), scored on top of the diagnosis.",
        "",
    ]
    return "\n".join(lines)


def write_reports(
    directory: Path, meta: dict[str, Any], results: list[dict[str, Any]]
) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    summary = summarize(results)
    slug = meta["model"].replace("/", "_").replace(":", "_")
    json_path = directory / f"{slug}.json"
    md_path = directory / f"{slug}.md"
    json_path.write_text(
        json.dumps({"meta": meta, "summary": summary, "results": results}, indent=2)
    )
    md_path.write_text(to_markdown(meta, results, summary))
    return json_path, md_path
