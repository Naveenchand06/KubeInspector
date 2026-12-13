# CLAUDE.md: working on KubeInspector

Secure, read-only-by-default Kubernetes diagnosis agent (Google ADK + kubernetes-mcp-server).
Design: `docs/design-v2.md`. Decisions: `docs/adr/`.

## Commands
- `uv sync --extra all`: install (Python 3.11, uv)
- `uv run ruff check . && uv run ruff format --check .`: lint
- `uv run pytest`: unit tests (kind tests excluded by default; coverage gate 80%)
- `KUBECONFIG=... KI_TEST_MCP_COMMAND=... uv run pytest -m kind tests/integration --no-cov`
- `uv run python -m evals.run --model heuristic --no-fail`: eval baseline (creates a kind cluster unless `--kubeconfig` is given)
- `uv run kubeinspector serve | ask | mcp-serve | playbooks | config`

## Map
- `kubeinspector/config.py`: all settings (pydantic-settings); validated at startup
- `kubeinspector/security/`: allowlist, redaction, untrusted envelope, budgets, `GuardrailPlugin` (the enforcement point)
- `kubeinspector/cluster/k8s_toolset.py`: generated MCP TOML config, minimal subprocess env, toolsets
- `kubeinspector/agents/investigator.py`: the single agent (`output_schema=Diagnosis`)
- `kubeinspector/service.py`: `InvestigationService`: one entry point for API, CLI, MCP, evals
- `kubeinspector/testing.py`: `ScriptedLlm`, `HeuristicLlm` (no-network models for tests/evals)
- `kubeinspector/static/`: vanilla JS UI, no inline script/style (strict CSP)
- `deploy/helm/kubeinspector/`: chart; `evals/`: scenarios + runner

## Invariants (don't break without an ADR)
1. Default is read-only at three layers: RBAC, MCP TOML (`read_only`, `toolsets=["core"]`, Secret denied), allowlist in `security/allowlist.py`. New tools are denied unless allowlisted.
2. Never expose `configuration_view`, delete tools, or Secret reads. Writes only with `TOOL_POLICY=read-write` + `require_confirmation`.
3. Every tool result goes through `GuardrailPlugin.after_tool` (redact → truncate → wrap as untrusted). Every LLM request goes through the egress sweep.
4. No `str(exc)` to clients; no secrets in logs/metrics/spans.
5. Frontend: only `textContent`, except the DOMPurify-sanitised Markdown sink. No CDNs.
6. No new runtime dependency without a justification comment in `pyproject.toml`.

## ADK gotchas (verified on google-adk 2.16)
- Plugins go on `App(plugins=...)`; `Runner(plugins=)` is deprecated. Exceptions raised in plugins come back wrapped in `RuntimeError`: walk `__cause__` (`service._find_cause`).
- `output_schema` + tools → the model ends with a `set_model_response` call; invalid JSON raises pydantic `ValidationError`.
- Use a callable instruction so `{...}` in text is not treated as state templating.
- `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS` defaults to true; we set it false.
- kubernetes-mcp-server v0.2.0 takes config via `--config` TOML; `disable_destructive` also hides exec/scale, so don't use it.

## Never
Commit secrets/kubeconfigs, read `.env` files in automation, or enable write/exec by default.
