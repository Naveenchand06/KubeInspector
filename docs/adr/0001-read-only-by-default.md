# ADR-0001: Read-only by default, enforced at three layers

Status: Accepted

## Context
v0.1 exposed every kubernetes-mcp-server tool to the LLM, including delete, exec and kubeconfig view. LLM agents can be steered by text they read (logs, annotations, events), so any tool the model holds can be used by an attacker who can write to a pod log.

## Decision
The agent is read-only unless an operator explicitly opts in. This is enforced independently at:
1. **RBAC** (Helm): the ServiceAccount gets only get/list/watch, and never `secrets`, `pods/exec`, `nodes/proxy` or `serviceaccounts/token`.
2. **MCP server config** (generated TOML): `read_only=true`, `toolsets=["core"]` (drops `configuration_view`), `disabled_tools` for deletes, and `denied_resources` for Secrets.
3. **In-process guardrail**: a tool allowlist plus the `GuardrailPlugin.before_tool` check, which fails closed for unknown tools, forbidden tools and Secret kinds.

## Consequences
Any single layer can fail (a misconfigured RBAC, an MCP upgrade that adds a tool) without the agent gaining write access. The cost: some diagnoses can't read Secret contents, which is intended.
