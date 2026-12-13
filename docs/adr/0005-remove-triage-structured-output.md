# ADR-0005: Replace the LLM triage agent with a deterministic brief + structured output

Status: Accepted

## Context
v0.1 spent one LLM call classifying the question into JSON before the investigator started, then returned free-form Markdown. That doubled latency and cost for little gain, and free text can't be scored or consumed by CLI/MCP clients.

## Decision
A deterministic `build_brief(prompt, namespace)` passes the question and scope. A single `LlmAgent` with `output_schema=Diagnosis` (pydantic) returns a validated object: category, confidence, evidence, affected resources and remediation. Invalid model output degrades to a fallback diagnosis (`outcome=invalid_output`) instead of a 500.

## Consequences
One fewer LLM round trip. The output is machine-readable for evals, `--json`, `--exit-code` and MCP. Some models handle schema + tools worse; the eval suite measures that per model.
