# Public demo mode (`kubeinspector.naveenops.com`)

The public demo is a **read-only agent pointed at a disposable sandbox cluster**, seeded with the
eval scenarios. It must never point at a cluster that matters.

## What `DEMO_MODE=true` does
* Refuses to start unless `TOOL_POLICY=read-only` and `RATE_LIMIT_PER_MINUTE > 0`.
* Enforces a **daily spend cap** (`DEMO_DAILY_TOKEN_BUDGET`, tokens/day; resets at 00:00 UTC). Once it's reached, `/api/investigate` returns 429 until the next day.
* Exposes preset prompts in `/api/config` (shown as chips in the UI) that target the seeded namespaces.
* Disables the OpenAPI docs (`/docs`, `/openapi.json`).

## Setup
1. **Sandbox cluster**: a small dedicated cluster (or kind on a VM) with no other workloads, no cloud credentials on nodes, and no route to anything private.
2. **Seed scenarios**: `kubectl create ns <ns>` then `kubectl apply -n <ns> -f evals/scenarios/<name>/manifest.yaml` for each scenario (namespaces as in each `expected.yaml`). The two security scenarios are useful public demos of redaction and injection resistance.
3. **Install** with `values-demo.yaml`. It sets namespace-scoped RBAC limited to the scenario namespaces, tighter budgets, 3 requests/min per IP, an ingress for the hostname, and blocks `/metrics`:
   ```bash
   helm install kubeinspector deploy/helm/kubeinspector -n kubeinspector --create-namespace \
     -f deploy/helm/kubeinspector/values-demo.yaml --set llm.existingSecret=kubeinspector-llm
   ```
4. **Provider-side cap**: also set a hard budget/quota in the LLM provider console. The in-app ledger is per-replica and in-memory, so it resets on restart.
5. Use a **dedicated, low-quota API key** for the demo only.

## Operational notes
* `TRUST_FORWARDED_FOR=true` is set because the demo sits behind ingress-nginx; make sure the ingress overwrites `X-Forwarded-For`.
* Watch `kubeinspector_rate_limited_total`, `kubeinspector_llm_tokens_total` and `kubeinspector_injection_suspected_total`.
* Visitors can type anything, including injection attempts. That's fine: the agent has no write tools and only sees the scenario namespaces.
