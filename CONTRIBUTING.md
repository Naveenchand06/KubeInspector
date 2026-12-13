# Contributing

Thanks for helping! Some ground rules keep KubeInspector safe and small.

## Setup
```bash
make install          # uv sync --extra all + pre-commit hooks
make lint test        # must be green; coverage gate is 80%
```
Integration tests need a kind cluster and `kubernetes-mcp-server` v0.2.0:
`KUBECONFIG=... KI_TEST_MCP_COMMAND=/path/to/kubernetes-mcp-server make test-kind`.

## Rules
* **Read-only stays the default.** A PR that widens the default tool set, RBAC, or MCP config needs an ADR.
* **No new dependency without a one-line justification** in `pyproject.toml` (see design-v2 §6).
* **No frontend framework or build step.** Vanilla JS; vendored libs via `scripts/vendor-frontend.sh`; no inline scripts/styles (CSP).
* **Never commit secrets or kubeconfigs.** gitleaks runs in pre-commit.
* Type hints everywhere, and docstrings that explain *why*. `ruff check` and `ruff format` must be clean.
* Behaviour changes come with tests. Security changes come with a test proving the bad thing can't happen.

## Adding a playbook
Add `kubeinspector/playbooks/data/<id>.yaml` (the schema is enforced by `tests/unit/test_playbooks.py`). Use only read-only tools in `diagnostic_steps`.

## Adding an eval scenario
Add `evals/scenarios/<name>/manifest.yaml` (no Namespace object) and `expected.yaml`. Run `make eval-baseline` to check it reaches its failure state.

## Commits / PRs
Conventional Commits (`feat:`, `fix:`, `docs:` …): release-please builds the changelog from them.
