"""Typed, validated application configuration.

Why one ``Settings`` object instead of scattered ``os.environ.get`` calls:
every security-relevant knob (tool policy, budgets, auth) is validated once at
startup, so a typo such as ``TOOL_POLICY=readonly`` fails fast instead of
silently falling back to a permissive default. Settings are injected into the
factories (agents, toolset, API) rather than read at import time, which keeps
tests hermetic.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class LlmProvider(StrEnum):
    """Supported LLM back-ends (see ADR-0003)."""

    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    OPENAI_COMPATIBLE = "openai-compatible"


class ToolPolicy(StrEnum):
    """What the agent is allowed to do to the cluster (see ADR-0001).

    ``read-only`` is the default and the only mode the Helm chart enables
    without an explicit values override. ``read-write`` still never executes a
    write on its own: write tools require human confirmation (ADR-0002).
    """

    READ_ONLY = "read-only"
    READ_WRITE = "read-write"


class McpTransport(StrEnum):
    STDIO = "stdio"
    SSE = "sse"
    HTTP = "http"


# Defaults only where a stable, documented model id exists; OpenAI(-compatible)
# deployments vary too much, so LLM_MODEL is required there.
DEFAULT_MODELS: dict[LlmProvider, str] = {
    LlmProvider.GEMINI: "gemini-3.5-flash",  # ADK 2.16's own default
    LlmProvider.ANTHROPIC: "claude-sonnet-5-5",
}


class Settings(BaseSettings):
    """All runtime configuration, read from the environment (and ``.env``)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- LLM -----------------------------------------------------------------
    llm_provider: LlmProvider = LlmProvider.GEMINI
    llm_model: str = Field(
        default="",
        # GOOGLE_GENAI_MODEL kept as an alias so v0.1 .env files keep working.
        validation_alias=AliasChoices("LLM_MODEL", "GOOGLE_GENAI_MODEL"),
    )
    llm_base_url: str | None = None
    llm_api_key: SecretStr | None = Field(
        default=None,
        description=(
            "Optional. Provider SDKs also read their native variables "
            "(GOOGLE_API_KEY, ANTHROPIC_API_KEY, OPENAI_API_KEY)."
        ),
    )
    llm_max_output_tokens: int = Field(default=4096, ge=256, le=65536)

    # --- Cluster access (MCP) ------------------------------------------------
    tool_policy: ToolPolicy = ToolPolicy.READ_ONLY
    mcp_k8s_transport: McpTransport = McpTransport.STDIO
    mcp_k8s_command: str = "kubernetes-mcp-server"
    mcp_k8s_args: str = ""
    mcp_k8s_server_url: str | None = None
    mcp_tool_timeout_seconds: float = Field(default=20.0, gt=0, le=300)
    mcp_k8s_extra_env: str = Field(
        default="",
        description=(
            "Comma-separated extra env var NAMES to forward to the MCP subprocess "
            "(e.g. AWS_PROFILE for EKS exec auth). Values are never logged."
        ),
    )

    # --- Excessive-agency budgets (per investigation) -------------------------
    max_tool_calls: int = Field(default=15, ge=1, le=100)
    max_llm_calls: int = Field(default=25, ge=2, le=200)
    max_total_tokens: int = Field(default=200_000, ge=1_000)
    investigation_timeout_seconds: float = Field(default=120.0, gt=0, le=900)
    max_tool_output_chars: int = Field(default=20_000, ge=1_000)
    max_concurrent_investigations: int = Field(default=4, ge=1, le=64)

    # --- API hardening ---------------------------------------------------------
    api_auth_token: SecretStr | None = None
    rate_limit_per_minute: int = Field(default=10, ge=0)
    max_request_bytes: int = Field(default=8_192, ge=512)
    max_prompt_chars: int = Field(default=2_000, ge=10, le=20_000)
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    trust_forwarded_for: bool = False

    # --- Demo mode (public sandbox; see docs/demo-mode.md) ---------------------
    demo_mode: bool = False
    demo_daily_token_budget: int = Field(default=2_000_000, ge=0)

    # --- Observability ---------------------------------------------------------
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["json", "text"] = "json"
    metrics_enabled: bool = True
    otel_enabled: bool = False
    otel_service_name: str = "kubeinspector"

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper(cls, v: object) -> object:
        return v.upper() if isinstance(v, str) else v

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, v: object) -> object:
        # Accept "a,b" from env in addition to JSON lists.
        if isinstance(v, str) and not v.strip().startswith("["):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("cors_allowed_origins")
    @classmethod
    def _no_wildcard(cls, v: list[str]) -> list[str]:
        if "*" in v:
            raise ValueError("CORS wildcard '*' is not allowed; list explicit origins")
        return v

    @model_validator(mode="after")
    def _validate_combinations(self) -> Settings:
        if not self.llm_model:
            default = DEFAULT_MODELS.get(self.llm_provider)
            if default is None:
                raise ValueError(
                    f"LLM_MODEL is required when LLM_PROVIDER={self.llm_provider.value}"
                )
            self.llm_model = default
        if self.llm_provider is LlmProvider.OPENAI_COMPATIBLE and not self.llm_base_url:
            raise ValueError("LLM_BASE_URL is required when LLM_PROVIDER=openai-compatible")
        if self.llm_base_url and self.llm_provider is LlmProvider.GEMINI:
            raise ValueError("LLM_BASE_URL is not supported for the gemini provider")
        if self.mcp_k8s_transport is not McpTransport.STDIO and not self.mcp_k8s_server_url:
            raise ValueError("MCP_K8S_SERVER_URL is required when MCP_K8S_TRANSPORT is sse/http")
        if self.demo_mode and self.tool_policy is not ToolPolicy.READ_ONLY:
            raise ValueError("DEMO_MODE requires TOOL_POLICY=read-only")
        if self.demo_mode and self.rate_limit_per_minute == 0:
            raise ValueError("DEMO_MODE requires a non-zero RATE_LIMIT_PER_MINUTE")
        return self

    @property
    def write_enabled(self) -> bool:
        return self.tool_policy is ToolPolicy.READ_WRITE

    def public_summary(self) -> dict[str, object]:
        """Non-sensitive view of the config, safe to show in the UI / logs."""
        return {
            "llm_provider": self.llm_provider.value,
            "llm_model": self.llm_model,
            "self_hosted_llm": self.llm_provider is LlmProvider.OPENAI_COMPATIBLE,
            "tool_policy": self.tool_policy.value,
            "write_enabled": self.write_enabled,
            "demo_mode": self.demo_mode,
            "auth_required": self.api_auth_token is not None,
            "max_tool_calls": self.max_tool_calls,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings. Tests construct ``Settings(...)`` directly instead."""
    return Settings()
