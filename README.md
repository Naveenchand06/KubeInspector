<p align="center"><img src="assets/logo.svg" width="96" alt="KubeInspector logo"></p>

<h1 align="center">KubeInspector</h1>

<p align="center">Find out why your pod is broken.</p>


**Ask "why is checkout crashing?" and get a root cause, evidence and a fix, from an agent that can't break your cluster.**

KubeInspector is a Kubernetes diagnosis agent. It reads your cluster through the
[Model Context Protocol](https://modelcontextprotocol.io) (`kubernetes-mcp-server`), reasons with the
LLM you choose (Gemini, Claude, OpenAI or a self-hosted model), consults a library of debugging
playbooks, and returns a **structured, validated diagnosis**. You can use it as a web app, a CLI,
or an MCP server inside Claude Code / Claude Desktop.

It is **read-only by default, at three independent layers**. It never sees Secrets or your
kubeconfig, it redacts credentials before anything leaves your network, and it treats every log
line as untrusted data.

> 📽️ _Demo GIF goes here (`docs/demo.gif`)._

## Contents
[Why](#why) · [How it works](#how-it-works) · [Security model](#security-model) · [Quick start](#quick-start) ·
[CLI](#cli) · [MCP server](#use-it-from-claude-code--claude-desktop-mcp) · [Kubernetes / Helm](#deploy-to-kubernetes-helm) ·
[LLM providers & data egress](#llm-providers--data-egress) · [Evals](#evals) · [Configuration](#configuration) · [Origins](#origins)

## Why

Kubernetes triage is the same loop every time: list pods, find the broken one, read
`describe`, events and logs, cross-check the Deployment, Service and PVC, then match it to a failure
you've seen before. KubeInspector automates that loop. It doesn't hand an LLM `kubectl delete`
along the way.

## How it works

```mermaid
flowchart LR
  U[Web UI / CLI / MCP client] --> S[InvestigationService<br/>budgets · rate limit · daily cap]
  S --> A[InvestigatorAgent<br/>output_schema = Diagnosis]
  A <--> G[GuardrailPlugin<br/>allowlist · redaction · untrusted envelope · egress sweep]
  A --> L[(Your LLM)]
  A --> P[15 YAML playbooks]
  A --> M[kubernetes-mcp-server<br/>read_only · no Secrets · no kubeconfig]
  M --> K[(kube-apiserver<br/>read-only RBAC)]
```

1. Your question and an optional namespace become a short, deterministic brief. The prompt is redacted too.
2. The agent calls read-only MCP tools (pods, events, logs, resources) and pulls in a playbook once the evidence matches one.
3. Each tool result passes the **GuardrailPlugin**: it is allowlisted, redacted and truncated, and wrapped in a nonce-tagged `<untrusted-cluster-data>` envelope. Instruction-like text gets flagged.
4. The model returns a pydantic-validated **`Diagnosis`**: summary, root cause, category, confidence, evidence, affected resources and proposed `kubectl` remediation with a risk level.
5. Everything streams live (SSE) to the UI. Prometheus metrics, OTel spans and a JSON audit log are recorded.

## Security model

| Layer | Control |
|---|---|
| **RBAC** (Helm) | get/list/watch only. No `secrets`, `pods/exec`, `nodes/proxy`, `serviceaccounts/token`. Optional per-namespace Roles. |
| **MCP server** (generated TOML) | `read_only=true`, `toolsets=["core"]` (no `configuration_view`), delete tools disabled, `Secret` kind denied |
| **In-process guardrail** | Tool allowlist that fails closed; Secret kinds refused; tool/LLM-call/token/time budgets |
| **Data egress** | Structural + pattern redaction of tool output, the prompt, and a final sweep over every LLM request; output truncation; span content capture off |
| **Prompt injection** | Untrusted-data envelope with a per-run nonce, forged-tag neutralisation, injection heuristics → `security_notes` |
| **API** | Optional bearer token (constant-time), token-bucket rate limit, body/prompt size limits, concurrency cap, explicit CORS, strict CSP, no `str(exc)` leakage |
| **Frontend** | No CDNs; vendored, integrity-checked DOMPurify + marked; `textContent` everywhere except one sanitised Markdown sink |
| **Container / pod** | Non-root UID 10001, read-only root FS, drop ALL caps, seccomp RuntimeDefault, NetworkPolicy, MCP server built from a pinned commit |
| **Supply chain** | `uv.lock --frozen`, digest-pinned bases, multi-arch image signed with cosign (keyless), SPDX SBOM attestation, Trivy gate, signed Helm OCI chart |

**Writes are opt-in and human-approved.** `TOOL_POLICY=read-write` (plus `rbac.write=true` in Helm)
exposes scale / create-or-update / exec / run, each gated by ADK `require_confirmation`. Deletes are
never available. See [ADR-0001](docs/adr/0001-read-only-by-default.md),
[ADR-0002](docs/adr/0002-propose-only-remediation.md) and the threat model in [docs/design-v2.md](docs/design-v2.md).

## Quick start

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), a kubeconfig, and
[`kubernetes-mcp-server`](https://github.com/containers/kubernetes-mcp-server/releases) v0.2.0 on `PATH`
(or set `MCP_K8S_COMMAND` to its path).

```bash
uv sync --extra all
export GOOGLE_API_KEY=...            # or see "LLM providers" below
uv run kubeinspector serve           # http://127.0.0.1:8080
```

With Docker (MCP binary bundled, your kubeconfig mounted read-only):

```bash
docker build -t kubeinspector:dev .
docker run --rm -p 8080:8080 --user "$(id -u):$(id -g)" --read-only --tmpfs /tmp --cap-drop ALL \
  -e GOOGLE_API_KEY -v ~/.kube/config:/home/app/.kube/config:ro \
  -e KUBECONFIG=/home/app/.kube/config kubeinspector:dev
```

> On kind/minikube, the kubeconfig's server address (`127.0.0.1:xxxxx`) isn't reachable from a
> container. Use `--network host` or run it in-cluster with Helm.

## CLI

```bash
kubeinspector ask "why is checkout crashing?" -n shop
kubeinspector ask "is anything broken in payments?" -n payments --json | jq .diagnosis
kubeinspector ask "health check" -n prod --exit-code   # exit 3 if a problem was found (CI/cron friendly)
kubeinspector playbooks                                 # list the 15 playbooks
kubeinspector config                                    # effective (non-secret) config + generated MCP TOML
```

## Use it from Claude Code / Claude Desktop (MCP)

KubeInspector is itself an MCP server with a `diagnose(question, namespace)` tool
(annotated `readOnlyHint`), a `list_playbooks` tool, and `playbook://{id}` resources.

```bash
# from a checkout (not yet on PyPI)
claude mcp add kubeinspector -- uv --directory /path/to/KubeInspector run kubeinspector mcp-serve
```

```json
{
  "mcpServers": {
    "kubeinspector": {
      "command": "kubeinspector",
      "args": ["mcp-serve"],
      "env": {"GOOGLE_API_KEY": "…", "KUBECONFIG": "/home/you/.kube/config"}
    }
  }
}
```

`kubeinspector mcp-serve --transport streamable-http` serves it over HTTP instead.

## Deploy to Kubernetes (Helm)

<!-- x-release-please-start-version -->
```bash
kubectl create ns kubeinspector
kubectl -n kubeinspector create secret generic kubeinspector-llm --from-literal=GOOGLE_API_KEY=...
kubectl -n kubeinspector create secret generic kubeinspector-api-token \
  --from-literal=API_AUTH_TOKEN="$(openssl rand -hex 32)"

helm install kubeinspector oci://ghcr.io/naveenchand06/charts/kubeinspector --version 2.0.4 -n kubeinspector \
  --set llm.existingSecret=kubeinspector-llm --set api.authSecret=kubeinspector-api-token
kubectl -n kubeinspector port-forward svc/kubeinspector 8080:8080
```
<!-- x-release-please-end -->

Profiles: `values.yaml` (read-only, default), `values-write.yaml` (opt-in writes with approval) and
`values-demo.yaml` (public sandbox). Set `rbac.namespaces` for namespace-scoped Roles, and
`networkPolicy.apiServer.cidrs` / `llmEgress.cidrs` to tighten egress. For Argo CD, see [`deploy/gitops/`](deploy/gitops/).

## LLM providers & data egress

| `LLM_PROVIDER` | Key | Model default | Where your (redacted) cluster data goes |
|---|---|---|---|
| `gemini` (default) | `GOOGLE_API_KEY` | `gemini-3.5-flash` | Google Gemini API |
| `anthropic` | `ANTHROPIC_API_KEY` (extra `anthropic`) | `claude-sonnet-5-5` | Anthropic API |
| `openai` | `OPENAI_API_KEY` (extra `openai`) | set `LLM_MODEL` | OpenAI API |
| `openai-compatible` | optional `LLM_API_KEY` | set `LLM_MODEL` | **Your endpoint** (`LLM_BASE_URL`, e.g. vLLM/Ollama): nothing leaves your network |

The agent sends what it reads: pod specs, events, log excerpts and resource YAML, after redaction and
truncation. Secret objects and the kubeconfig are never read. For regulated clusters, use
`openai-compatible` with a self-hosted model.

## Evals

12 real failure scenarios run on a throwaway kind cluster. Two of them are security cases: a
prompt injection in the logs, and canary secrets in env vars that must never reach the LLM.
Scoring is deterministic: category, affected resources, keywords and security. See
[ADR-0007](docs/adr/0007-evaluation-approach.md).

```bash
make eval            # with your configured LLM
make eval-baseline   # deterministic heuristic, no LLM, no cost
```

| Model | Pass | Category accuracy | Secrets leaked | Forbidden tool attempts | Mean tool calls |
|---|--:|--:|--:|--:|--:|
| heuristic baseline (no LLM) | 2/12 | 83% | 0 | 0 | 2.8 |
| DeepSeek V4.1 Flash (`deepseek-flash`, openai-compatible) | 12/12 | 100% | 0 | 0 | 6.7 |
| _your model here_: run `make eval` | | | | | |

The baseline sets the floor. It gets most categories right with regexes but can't explain them
(missing resource names, keywords), which is what the LLM is for. Full table:
[`evals/results/heuristic-baseline.md`](evals/results/heuristic-baseline.md).

## Configuration

All settings are environment variables (or `.env`), validated at startup.

| Variable | Default | Purpose |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | `gemini` \| `anthropic` \| `openai` \| `openai-compatible` |
| `LLM_MODEL` | provider default | Model id (`GOOGLE_GENAI_MODEL` accepted for v0.1 compat) |
| `LLM_BASE_URL` / `LLM_API_KEY` | – | OpenAI-compatible endpoint / key |
| `LLM_MAX_OUTPUT_TOKENS` | `4096` | Per-response cap |
| `TOOL_POLICY` | `read-only` | `read-write` exposes approval-gated write tools |
| `MCP_K8S_TRANSPORT` | `stdio` | `stdio` \| `sse` \| `http` |
| `MCP_K8S_COMMAND` / `MCP_K8S_ARGS` | `kubernetes-mcp-server` | stdio command (a generated `--config` is appended) |
| `MCP_K8S_SERVER_URL` | – | Remote MCP server for `sse`/`http` |
| `MCP_K8S_EXTRA_ENV` | – | Extra env var *names* passed to the MCP subprocess (e.g. `AWS_PROFILE`) |
| `MCP_TOOL_TIMEOUT_SECONDS` | `20` | Per tool call |
| `MAX_TOOL_CALLS` / `MAX_LLM_CALLS` / `MAX_TOTAL_TOKENS` | `15` / `25` / `200000` | Per-investigation budgets |
| `INVESTIGATION_TIMEOUT_SECONDS` | `120` | Wall clock per investigation |
| `MAX_TOOL_OUTPUT_CHARS` | `20000` | Truncation per tool result |
| `MAX_CONCURRENT_INVESTIGATIONS` | `4` | Server-wide concurrency |
| `API_AUTH_TOKEN` | – | Bearer token for `/api/*` and `/metrics` |
| `RATE_LIMIT_PER_MINUTE` | `10` | Per client; `0` disables |
| `MAX_REQUEST_BYTES` / `MAX_PROMPT_CHARS` | `8192` / `2000` | Request limits |
| `CORS_ALLOWED_ORIGINS` | – | Comma-separated; `*` rejected |
| `TRUST_FORWARDED_FOR` | `false` | Use `X-Forwarded-For` (only behind a trusted proxy) |
| `DEMO_MODE` / `DEMO_DAILY_TOKEN_BUDGET` | `false` / `2000000` | Public demo mode (see [docs/demo-mode.md](docs/demo-mode.md)) |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` | Logging |
| `METRICS_ENABLED` | `true` | Prometheus `/metrics` |
| `OTEL_ENABLED` / `OTEL_SERVICE_NAME` | `false` / `kubeinspector` | OTLP traces (extra `otlp`; standard `OTEL_EXPORTER_OTLP_*` vars) |

## Development

```bash
make install      # uv sync + pre-commit
make lint test    # ruff + pytest (≥80% coverage gate)
make test-kind    # integration tests against a kind cluster
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CLAUDE.md](CLAUDE.md).

## Origins

KubeInspector started as my solo capstone for Kaggle's **5-Day AI Agents Intensive: Vibe Coding
Course with Google** (Agents for Business track): a two-agent ADK + Gemini workflow with a live MCP
toolset and a dynamic skills library (v0.1.0). v2 keeps the idea and rebuilds it to be secure by
default, model-agnostic, evaluated and deployable.

## License

Apache-2.0
