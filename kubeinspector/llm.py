"""Model-agnostic LLM construction (ADR-0003).

Verified against google-adk 2.16: ADK ships *native* model classes for
Gemini (``Gemini``), Anthropic (``AnthropicLlm``, needs the ``anthropic``
package) and OpenAI (``OpenAILlm``, needs ``openai``; its ``base_url`` makes
it work with any OpenAI-compatible server such as vLLM, Ollama or LM Studio).
So we do **not** need LiteLLM: one fewer large dependency with a history of
supply-chain incidents, and one fewer translation layer between ADK and the
provider.

Redaction is not done here: it runs in the guard plugin's
``before_model_callback``, which sits in front of every provider equally.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from kubeinspector.config import LlmProvider, Settings

if TYPE_CHECKING:
    from google.adk.models.base_llm import BaseLlm


class ProviderNotInstalledError(RuntimeError):
    pass


def build_model(settings: Settings) -> str | BaseLlm:
    """Return what ``LlmAgent(model=...)`` should receive for these settings."""
    provider = settings.llm_provider
    api_key = settings.llm_api_key.get_secret_value() if settings.llm_api_key else None

    if provider is LlmProvider.GEMINI:
        if api_key:
            from google.adk.models.google_llm import Gemini

            return Gemini(model=settings.llm_model, client_kwargs={"api_key": api_key})
        # ADK resolves "gemini-*" strings natively; the SDK reads GOOGLE_API_KEY.
        return settings.llm_model

    if provider is LlmProvider.ANTHROPIC:
        try:
            from google.adk.models.anthropic_llm import AnthropicLlm
        except ImportError as exc:  # pragma: no cover - depends on extras
            raise ProviderNotInstalledError(
                "LLM_PROVIDER=anthropic needs: pip install 'kubeinspector[anthropic]'"
            ) from exc
        try:
            import anthropic
        except ImportError as exc:
            raise ProviderNotInstalledError(
                "LLM_PROVIDER=anthropic needs: pip install 'kubeinspector[anthropic]'"
            ) from exc
        llm = AnthropicLlm(model=settings.llm_model, max_tokens=settings.llm_max_output_tokens)
        if api_key or settings.llm_base_url:
            llm.client = anthropic.AsyncAnthropic(api_key=api_key, base_url=settings.llm_base_url)
        return llm

    # OPENAI / OPENAI_COMPATIBLE
    try:
        import openai  # noqa: F401  (fail early with a helpful message)
        from google.adk.integrations.openai import OpenAILlm
    except ImportError as exc:
        raise ProviderNotInstalledError(
            f"LLM_PROVIDER={provider.value} needs: pip install 'kubeinspector[openai]'"
        ) from exc
    if provider is LlmProvider.OPENAI_COMPATIBLE and not api_key:
        # Many self-hosted servers ignore the key, but the SDK requires one.
        api_key = "not-needed"
    return OpenAILlm(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=api_key,
        max_tokens=settings.llm_max_output_tokens,
    )
