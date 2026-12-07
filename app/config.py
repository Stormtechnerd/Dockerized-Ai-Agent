"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MODEL = "gpt-4o-mini"


class Settings(BaseSettings):
    """All runtime configuration. Secrets are only ever read from the environment."""

    model_config = SettingsConfigDict(
        # Local dev: the repo-root .env (run from backend/) or a .env in the cwd; later files win.
        # In Docker neither file exists — Compose injects the variables directly.
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    app_name: str = "Dockerized AI Agent"
    app_version: str = "1.0.0"

    # --- AI provider -------------------------------------------------------
    ai_provider: str = "openai"  # "openai" (any OpenAI-compatible API) or "mock"
    mock_mode: bool = False
    openai_api_key: str = ""
    openai_model: str = DEFAULT_MODEL
    openai_base_url: str = ""  # optional: OpenAI-compatible endpoint (Gemini, Azure, Ollama...)
    llm_timeout_seconds: float = 60.0

    # --- Tools ---------------------------------------------------------------
    tavily_api_key: str = ""
    search_timeout_seconds: float = 15.0

    # --- Agent safeguards ------------------------------------------------------
    max_agent_steps: int = 6  # LLM round-trips per request
    max_tool_calls: int = 10  # tool executions per request
    history_window: int = 20  # past messages fed back as context
    max_message_chars: int = 8000

    # --- Storage -----------------------------------------------------------------
    storage_dir: Path = Path("storage")
    max_upload_mb: int = 10

    # --- Server ---------------------------------------------------------------------
    cors_origins: str = "*"
    log_level: str = "INFO"

    @field_validator("ai_provider", mode="before")
    @classmethod
    def _provider(cls, v: object) -> str:
        value = str(v or "openai").strip().lower()
        return value if value in {"openai", "mock"} else "openai"

    @field_validator("openai_model", mode="before")
    @classmethod
    def _model(cls, v: object) -> str:
        return str(v).strip() if v and str(v).strip() else DEFAULT_MODEL

    @field_validator("mock_mode", mode="before")
    @classmethod
    def _mock(cls, v: object) -> object:
        return False if v is None or (isinstance(v, str) and not v.strip()) else v

    @field_validator("openai_api_key", "tavily_api_key", "openai_base_url", mode="before")
    @classmethod
    def _strip(cls, v: object) -> str:
        return str(v or "").strip()

    # --- Derived values ----------------------------------------------------------------
    @property
    def effective_mode(self) -> str:
        """'mock' when explicitly requested or when no API key is configured."""
        if self.mock_mode or self.ai_provider == "mock" or not self.openai_api_key:
            return "mock"
        return "openai"

    @property
    def mock_reason(self) -> str | None:
        if self.effective_mode != "mock":
            return None
        if self.mock_mode or self.ai_provider == "mock":
            return "Mock mode enabled by configuration."
        return "No OPENAI_API_KEY configured — running in mock mode."

    @property
    def database_path(self) -> Path:
        return self.storage_dir / "agent.db"

    @property
    def upload_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
