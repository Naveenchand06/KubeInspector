# ADR-0003: Model-agnostic via ADK native model classes (no LiteLLM)

Status: Accepted

## Context
Users want Gemini, Claude, OpenAI or a self-hosted model (vLLM, Ollama) for data-residency reasons. LiteLLM would add a large dependency tree and a history of supply-chain incidents.

## Decision
`kubeinspector.llm.build_model` maps `LLM_PROVIDER` to ADK's own classes: `Gemini`, `AnthropicLlm` (extra `anthropic`), and `OpenAILlm` with `base_url` (extra `openai`) for OpenAI and any OpenAI-compatible endpoint. The provider SDKs are optional extras, and a missing extra raises a clear `ProviderNotInstalledError`.

## Consequences
Fewer transitive deps and one code path per provider. Providers without an OpenAI-compatible API are not supported directly. The README documents what data leaves the network per provider.
