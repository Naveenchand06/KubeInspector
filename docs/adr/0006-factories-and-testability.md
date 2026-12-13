# ADR-0006: Factories, validated settings, no import-time side effects

Status: Accepted

## Decision
All wiring happens in factories: `get_settings()`, `create_app(settings, service)`, `InvestigationService(settings, model, toolsets)`, `build_k8s_toolsets`, `build_model`, `build_mcp_server`. Settings are a pydantic-settings model validated at startup, and invalid combinations (demo + write, openai-compatible without base URL) fail fast. Tests inject `ScriptedLlm`/`HeuristicLlm` and fake toolsets, so the guardrails are tested end-to-end through the real ADK runner without network or cluster.

## Consequences
Unit tests run with no network (151+ tests, under 20 s). Integration tests against kind are marked `kind` and run separately.
