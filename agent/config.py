"""Typed application settings for the ADK-based Elastic APM agent.

Loaded from environment / ``.env``. Unknown keys are ignored so the same file
can also feed the Node WhatsApp bridge.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ---- Model provider ----
    model_provider: Literal["openrouter", "gemini"] = Field(default="openrouter")

    # OpenRouter (used when model_provider=openrouter, via LiteLLM).
    openrouter_api_key: str = Field(default="")
    openrouter_model: str = Field(default="google/gemini-2.5-flash")

    # Gemini direct via Google AI Studio (used when model_provider=gemini).
    google_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.0-flash")

    # ---- LLM generation ----
    llm_temperature: float = Field(default=0.4, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=512, ge=1)

    # ---- Server ----
    agent_host: str = Field(default="0.0.0.0")
    agent_port: int = Field(default=8000, ge=1, le=65535)
    log_level: str = Field(default="INFO")

    # ---- ADK ----
    adk_app_name: str = Field(default="holocron-elastic-apm-agent")

    # ---- MCP: Elastic APM ----
    mcp_elastic_apm_url: str = Field(default="http://0.0.0.0:8008/mcp")
    mcp_timeout_seconds: float = Field(default=30.0, ge=1.0)

    @property
    def active_model_id(self) -> str:
        """Human-readable id of whichever model is active (for logs / health)."""
        return self.gemini_model if self.model_provider == "gemini" else self.openrouter_model


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
