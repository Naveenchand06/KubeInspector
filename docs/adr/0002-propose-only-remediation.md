# ADR-0002: Remediation is proposed, never executed autonomously

Status: Accepted

## Context
Users want fixes, not just diagnoses. Letting the agent apply them makes a prompt-injection or hallucination bug into a production incident.

## Decision
`Diagnosis.remediation` holds descriptions, `kubectl` commands and a risk level for a human to run. With `TOOL_POLICY=read-write` (opt-in, plus Helm `rbac.write=true`), a small set of write tools (`resources_scale`, `resources_create_or_update`, `pods_exec`, `pods_run`) becomes visible. Each one is wrapped with ADK `require_confirmation=True`, so the run pauses with an `approval_required` event until a human approves. Deletes are never available. The UI shows a red READ-WRITE banner and every write attempt is audit-logged.

## Consequences
Slower "fix it" loop and safer by construction. Approval resumption in the web UI is intentionally minimal; the main path is copy-paste of the proposed command.
