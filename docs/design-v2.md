# KubeInspector v2 — design

Status: implemented on branch `v2` (2.0.0.dev0). Phase 0 of the v2 plan.

## 1. Where v0.1 was

```
Browser ──POST /api/investigate──▶ FastAPI ──▶ ADK Workflow
                                                ├─ TriageAgent (LLM: classify question → JSON)
                                                └─ InvestigatorAgent (LLM)
                                                      ├─ McpToolset → uvx kubernetes-mcp-server (all tools, read+write)
                                                      └─ playbook tools (Python dict)
```

* One Gemini model hard-coded through env; two LLM calls minimum per question.
* The MCP server was launched with `os.environ.copy()`, so the full default tool set was exposed, including `pods_delete`, `resources_delete`, `pods_exec` and `configuration_view`.
* The frontend was one HTML file that rendered model output with `marked` from a CDN straight into `innerHTML`.

## 2. Security findings in v0.1 (ranked)

| # | Severity | Finding | Fixed by |
|---|---|---|---|
| 1 | Critical | Agent had **write/exec/delete** tools (`pods_delete`, `resources_delete`, `pods_exec`, `resources_create_or_update`, `resources_scale`). One prompt injection in a pod log could delete workloads. | Read-only by default at 3 layers (ADR-0001); writes opt-in + human approval (ADR-0002) |
| 2 | Critical | **`configuration_view`** returns the kubeconfig (server URLs, possibly tokens/certs) to the LLM. | `toolsets=["core"]` + `disabled_tools` + allowlist |
| 3 | High | **Secrets readable**: `resources_get kind=Secret` sent base64 secret data to a third-party LLM. | MCP `denied_resources`, allowlist kind check, RBAC without `secrets`, structural redaction |
| 4 | High | **Stored/reflected XSS**: model output (influenced by cluster data) rendered with `marked` → `innerHTML`, no sanitizer; prompt echoed via `innerHTML` (self-XSS). | DOMPurify, `textContent` everywhere else, strict CSP, no inline scripts (`tests/unit/test_frontend.py`) |
| 5 | High | **Prompt injection**: tool output went to the model as-is, so log lines could carry instructions. | Nonce-tagged untrusted-data envelope, injection heuristics, security notes, eval scenario `injection-in-logs` (ADR-0004) |
| 6 | High | **Credential leak to subprocess**: `os.environ.copy()` handed `GOOGLE_API_KEY` etc. to the MCP server. | `build_mcp_env` minimal allowlisted env |
| 7 | High | **No authN, rate limiting or request limits** on an endpoint that spends LLM money and reads the cluster. | Bearer token (constant-time), token-bucket rate limit, body/prompt limits, concurrency semaphore, daily token ledger |
| 8 | Medium | **Supply chain**: `uvx kubernetes-mcp-server` downloads an unpinned binary from GitHub *at runtime*; CDN scripts without SRI; flaticon hotlink. | MCP server built from a pinned commit in the Dockerfile; vendored, integrity-checked JS; no third-party origins |
| 9 | Medium | **Unbounded loops/cost**: no tool, LLM-call, token or wall-clock budgets. | `Budgets` + `GuardrailPlugin` + `RunConfig.max_llm_calls` + `asyncio.timeout` |
| 10 | Medium | **Error detail leakage**: `str(exc)` streamed to the browser. | Generic error codes; details only in server logs |
| 11 | Medium | **Telemetry leakage**: ADK captures prompt/response content in spans by default. | `ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS=false` by default |
| 12 | Low | Sessions never deleted (memory growth, data retention). | Session deleted in `finally` |
| 13 | Low | Import-time side effects (env loading, toolset construction) made testing and config validation hard. | Factories (`create_app`, `build_*`), pydantic-settings validated at startup (ADR-0006) |
| 14 | Low | Container: root user, no healthcheck, unpinned deps, `.DS_Store` committed. | Non-root UID 10001, read-only rootfs compatible, `uv.lock --frozen`, pinned base digest |

## 3. Target architecture

```mermaid
flowchart LR
  subgraph Clients
    UI[Web UI<br/>CSP + DOMPurify]
    CLI[kubeinspector ask]
    MCPC[MCP clients<br/>Claude Code / Desktop]
  end
  UI -->|SSE, bearer, rate limit| API[FastAPI<br/>create_app]
  CLI --> SVC
  MCPC -->|stdio / HTTP| MCPS[kubeinspector mcp-serve]
  API --> SVC[InvestigationService<br/>budgets · semaphore · daily ledger]
  MCPS --> SVC
  SVC --> AG[InvestigatorAgent<br/>output_schema=Diagnosis]
  AG <-->|before/after tool+model| GP[GuardrailPlugin<br/>allowlist · redaction · untrusted envelope · budgets · egress sweep]
  AG --> LLM[(LLM provider<br/>Gemini / Anthropic / OpenAI / self-hosted)]
  AG --> PB[Playbooks YAML]
  AG --> K8S[kubernetes-mcp-server<br/>read_only · toolsets=core · deny Secret]
  K8S -->|ServiceAccount, read-only RBAC| APISERVER[(kube-apiserver)]
```

Request flow: build a deterministic brief → open an investigation context (nonce, budgets) → the agent calls tools. Every call passes the allowlist, and every result is redacted, truncated and wrapped as untrusted data. The model returns a validated `Diagnosis`. Events stream as SSE, metrics and audit logs are recorded, and the session is deleted.

## 4. Threat model (STRIDE-lite)

| Threat | Example | Mitigations |
|---|---|---|
| **S**poofing | Anyone on the network drives investigations | `API_AUTH_TOKEN` bearer, NetworkPolicy ingress, ingress auth in demo |
| **T**ampering | Prompt injection in logs/annotations tells the agent to delete things | No write tools (3 layers), untrusted envelope, injection detection, writes need human approval |
| **R**epudiation | "Who asked the agent to scale prod?" | JSON audit log per investigation/tool call with request id; write tools always audit-logged |
| **I**nformation disclosure | Secrets/kubeconfig/tokens sent to LLM vendor; XSS exfiltration | Secret denial + RBAC, redaction (structural + patterns), egress sweep, no `configuration_view`, CSP, span content off |
| **D**enial of service / cost | Loops, huge logs, request floods → LLM bill | Tool/LLM/token/time budgets, output truncation, rate limit, concurrency cap, daily token ledger |
| **E**levation of privilege | Agent's SA used to exec into pods / read node proxy | RBAC excludes `pods/exec`, `nodes/proxy`, `secrets`, `serviceaccounts/token`; hardened pod (non-root, RO rootfs, drop ALL, seccomp) |

Residual risks: the agent can still read (and send to the LLM vendor) non-Secret data that contains secrets, such as a ConfigMap with an API key that redaction misses. Use a self-hosted model for sensitive clusters. The LLM can still be misled into a *wrong diagnosis* by injected text; it can't be made to act.

## 5. Phase plan and acceptance criteria

| Phase | Deliverable | Acceptance (verified) |
|---|---|---|
| 0 | This doc, ADRs, CLAUDE.md | Findings ranked, architecture + threat model |
| 1 | Package layout, settings, uv lock, CI, pre-commit | `ruff check`, `pytest` ≥80% coverage green |
| 2 | Read-only MCP config, allowlist, redaction, injection handling, budgets, API hardening, frontend hardening, Helm | Secret get denied on real kind cluster; canary secret never in LLM egress; no write tools listed; CSP header without `unsafe-inline` |
| 3 | Gemini/Anthropic/OpenAI/compatible providers | `build_model` unit tests per provider; no LiteLLM |
| 4 | `Diagnosis` schema, CLI, MCP server, 15 YAML playbooks | Schema tests; CLI exit codes; MCP tool annotations read-only |
| 5 | Eval suite (12 scenarios incl. 2 security), reports | Heuristic baseline runs end-to-end on kind; 0 secrets leaked |
| 6 | OTel traces, Prometheus metrics, JSON + audit logs | `/metrics` exposes `kubeinspector_*`; span content capture off |
| 7 | Multi-arch signed image, SBOM, Trivy gate, Helm OCI, release-please, Argo CD app | Docker build + Helm lint in CI |
| 8 | README, SECURITY, CONTRIBUTING, templates, demo-mode docs | — |

## 6. Dependency budget

Runtime deps and why each exists: `google-adk` (agent runtime), `mcp` (MCP server mode), `fastapi` + `uvicorn` (API), `pydantic` + `pydantic-settings` (schemas, config), `pyyaml` (playbooks, redaction), `click` (CLI), `prometheus-client` (metrics). Optional extras: `anthropic`, `openai`, `opentelemetry-exporter-otlp`. Removed: LiteLLM (ADR-0003) and `python-dotenv` (pydantic-settings reads `.env`). Frontend: DOMPurify + marked, vendored (ADR-0008).
