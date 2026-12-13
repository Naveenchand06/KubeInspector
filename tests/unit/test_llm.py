"""Provider factory: one config switch, native ADK model classes, no LiteLLM."""

from __future__ import annotations

from google.adk.integrations.openai import OpenAILlm
from google.adk.models.anthropic_llm import AnthropicLlm
from google.adk.models.google_llm import Gemini

from kubeinspector.llm import build_model
from tests.conftest import make_settings


def test_gemini_default_is_a_model_string() -> None:
    assert build_model(make_settings()) == "gemini-3.5-flash"


def test_gemini_with_explicit_key() -> None:
    m = build_model(make_settings(llm_api_key="AIza-test"))
    assert isinstance(m, Gemini)
    assert m.client_kwargs == {"api_key": "AIza-test"}


def test_anthropic() -> None:
    m = build_model(make_settings(llm_provider="anthropic", llm_api_key="sk-ant-test"))
    assert isinstance(m, AnthropicLlm)
    assert m.model == "claude-sonnet-5-5"


def test_openai_compatible_self_hosted() -> None:
    m = build_model(
        make_settings(
            llm_provider="openai-compatible",
            llm_model="Qwen/Qwen2.5-7B-Instruct",
            llm_base_url="http://vllm.ai.svc:8000/v1",
        )
    )
    assert isinstance(m, OpenAILlm)
    assert m.base_url == "http://vllm.ai.svc:8000/v1"
    assert m.model == "Qwen/Qwen2.5-7B-Instruct"


def test_openai() -> None:
    m = build_model(
        make_settings(llm_provider="openai", llm_model="gpt-5-mini", llm_api_key="sk-x")
    )
    assert isinstance(m, OpenAILlm)
    assert m.base_url is None
