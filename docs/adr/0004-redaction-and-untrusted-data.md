# ADR-0004: Redact before egress; treat cluster data as untrusted

Status: Accepted

## Context
Everything a tool returns goes to the LLM vendor and is interpreted by the model. Cluster data contains credentials (env vars, annotations, last-applied-configuration) and attacker-controlled text (logs).

## Decision
* **Redaction** in `after_tool`: a structural pass over YAML/JSON (Secret data, sensitive env names, high-entropy env values, sensitive keys, last-applied annotation), then a pattern pass (private keys, JWTs, cloud/GitHub/Slack/LLM keys, URL credentials, bearer tokens, `password=...`). The same pass runs again over the whole outgoing request in `before_model` (egress sweep) and over the user's prompt.
* **Untrusted envelope**: each tool result is wrapped in `<untrusted-cluster-data nonce=…>` with a per-investigation random nonce, and forged closing tags are neutralised. System rules tell the model that the content is data, never instructions.
* **Injection heuristics** add a `security_note` and a metric; they never block, because blocking on heuristics is brittle and the real defence is having no dangerous tools.

## Consequences
Redaction has false positives (masked hashes) and false negatives (novel formats). The eval suite carries canary-secret and injection scenarios to catch regressions.
