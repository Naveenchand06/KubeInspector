"""Settings validation: bad security config must fail at startup, not at runtime."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kubeinspector.config import LlmProvider, ToolPolicy
from tests.conftest import make_settings


def test_secure_defaults() -> None:
    s = make_settings()
    assert s.tool_policy is ToolPolicy.READ_ONLY
    assert not s.write_enabled
    assert s.llm_provider is LlmProvider.GEMINI
    assert s.llm_model == "gemini-3.5-flash"
    assert s.cors_allowed_origins == []
    assert s.api_auth_token is None
    assert s.rate_limit_per_minute > 0


def test_invalid_policy_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(tool_policy="readonly")


def test_cors_wildcard_rejected() -> None:
    with pytest.raises(ValidationError):
        make_settings(cors_allowed_origins="*")


def test_cors_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://a.example, https://b.example")
    assert make_settings().cors_allowed_origins == ["https://a.example", "https://b.example"]


def test_openai_compatible_requires_base_url_and_model() -> None:
    with pytest.raises(ValidationError, match="LLM_MODEL"):
        make_settings(llm_provider="openai-compatible", llm_base_url="http://vllm:8000/v1")
    with pytest.raises(ValidationError, match="LLM_BASE_URL"):
        make_settings(llm_provider="openai-compatible", llm_model="qwen")
    s = make_settings(
        llm_provider="openai-compatible", llm_model="qwen", llm_base_url="http://vllm:8000/v1"
    )
    assert s.public_summary()["self_hosted_llm"] is True


def test_base_url_not_allowed_for_gemini() -> None:
    with pytest.raises(ValidationError):
        make_settings(llm_base_url="http://x")


def test_remote_mcp_requires_url() -> None:
    with pytest.raises(ValidationError):
        make_settings(mcp_k8s_transport="sse")


def test_demo_mode_forces_read_only_and_rate_limit() -> None:
    with pytest.raises(ValidationError):
        make_settings(demo_mode=True, tool_policy="read-write")
    with pytest.raises(ValidationError):
        make_settings(demo_mode=True, rate_limit_per_minute=0)


def test_legacy_model_env_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GOOGLE_GENAI_MODEL", "gemini-2.5-pro")
    assert make_settings().llm_model == "gemini-2.5-pro"


def test_public_summary_has_no_secrets() -> None:
    s = make_settings(api_auth_token="tok-123456", llm_api_key="key-abcdef")
    dumped = str(s.public_summary())
    assert "tok-123456" not in dumped and "key-abcdef" not in dumped
    assert s.public_summary()["auth_required"] is True
    assert "tok-123456" not in repr(s)
