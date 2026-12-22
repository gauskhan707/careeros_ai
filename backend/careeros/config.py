"""Application configuration for CareerOS AI with safe local-first defaults."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Tuple, Type

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parents[2]


def normalize_database_url(url: str) -> str:
    """Ensure generic postgres:// and postgresql:// URLs use the installed psycopg v3 driver."""
    clean = str(url or "").strip()
    if clean.startswith("postgres://"):
        return "postgresql+psycopg://" + clean[len("postgres://") :]
    if clean.startswith("postgresql://"):
        return "postgresql+psycopg://" + clean[len("postgresql://") :]
    return clean


def _dotenv_disabled() -> bool:
    return os.getenv("CAREEROS_DISABLE_DOTENV", "").strip().lower() in {"1", "true", "yes"}


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment and optional local .env file."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: Type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> Tuple[PydanticBaseSettingsSource, ...]:
        if _dotenv_disabled():
            return (init_settings, env_settings, file_secret_settings)
        return (init_settings, env_settings, dotenv_settings, file_secret_settings)

    careeros_env: str = Field(default="development")
    careeros_jobs_only: bool = False
    careeros_host: str = Field(default="127.0.0.1")
    careeros_port: int = Field(default=8000)
    careeros_cors_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")
    careeros_auth_token: str = Field(default="")
    careeros_secret_key: str = Field(default="dev-local-only-secret-change-me")
    careeros_database_url: str = Field(
        default=f"sqlite:///{(ROOT_DIR / 'data' / 'careeros.db').as_posix()}"
    )

    @field_validator("careeros_database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, value: str) -> str:
        return normalize_database_url(value)

    careeros_dry_run_default: bool = Field(default=True)
    careeros_max_monthly_usd_budget: float = Field(default=0.0, ge=0.0)
    careeros_max_daily_provider_calls: int = Field(default=100, ge=1)
    careeros_log_level: str = Field(default="INFO")

    careeros_llm_provider: str = Field(default="none")
    openai_api_key: str = Field(default="")
    anthropic_api_key: str = Field(default="")
    gemini_api_key: str = Field(default="")
    ollama_base_url: str = Field(default="http://127.0.0.1:11434")

    adzuna_app_id: str = Field(default="")
    adzuna_app_key: str = Field(default="")
    careeros_adzuna_countries: str = Field(default="in,gb,de,nl,ca,au,sg")
    jooble_api_key: str = Field(default="", repr=False)
    usajobs_api_key: str = Field(default="", repr=False)
    usajobs_user_agent: str = Field(default="")
    reed_api_key: str = Field(default="", repr=False)
    norway_nav_token: str = Field(default="", repr=False)
    tavily_api_key: str = Field(default="", repr=False)
    brave_search_api_key: str = Field(default="", repr=False)
    careeros_brave_max_cost_per_request_usd: float | None = Field(default=None, ge=0.0)
    careeros_india_shortlist_max_results: int = Field(default=20, ge=1, le=50)
    tavily_monthly_free_credits: int = Field(default=1000, ge=0)
    international_discovery_enabled: bool = Field(default=False)
    exa_api_key: str = Field(default="")
    jsearch_api_key: str = Field(default="")
    theirstack_api_key: str = Field(default="")

    gmail_readonly_token: str = Field(default="", repr=False)
    calendar_readonly_token: str = Field(default="", repr=False)
    google_client_id: str = Field(default="")
    google_client_secret: str = Field(default="")
    google_redirect_uri: str = Field(
        default="http://127.0.0.1:8000/api/integrations/google/callback"
    )

    careeros_incremental_enabled: bool = False
    careeros_scheduler_enabled: bool = Field(default=False)
    careeros_timezone: str = Field(default="Asia/Kolkata")
    careeros_discovery_cron: str = Field(default="0 6 * * *")
    careeros_briefing_cron: str = Field(default="0 8 * * *")
    careeros_feature_daily_decision_brief: bool = Field(default=False)
    careeros_feature_learning_loop: bool = Field(default=False)
    careeros_feature_interview_brief: bool = Field(default=False)

    data_dir: Path = Field(default=ROOT_DIR / "data")

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [
            origin.strip().rstrip("/") for origin in self.careeros_cors_origins.split(",") if origin.strip()
        ]
        render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if self.careeros_env == "production" and "careeros_cors_origins" not in self.model_fields_set:
            origins = []
        if render_url and render_url.startswith(("https://", "http://")) and render_url not in origins:
            origins.append(render_url)
        return origins

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def capability_flags(self) -> dict[str, bool]:
        """Return non-secret boolean availability flags for external integrations."""
        return {
            "openai_llm": bool(self.openai_api_key.strip()),
            "anthropic_llm": bool(self.anthropic_api_key.strip()),
            "gemini_llm": bool(self.gemini_api_key.strip()),
            "adzuna": bool(self.adzuna_app_id.strip() and self.adzuna_app_key.strip()),
            "jooble": bool(self.jooble_api_key.strip()),
            "usajobs": bool(self.usajobs_api_key.strip() and self.usajobs_user_agent.strip()),
            "reed_uk": bool(self.reed_api_key.strip()),
            "norway_nav": bool(self.norway_nav_token.strip()),
            "brave_search": bool(self.brave_search_api_key.strip()),
            "exa": bool(self.exa_api_key.strip()),
            "jsearch": bool(self.jsearch_api_key.strip()),
            "theirstack": bool(self.theirstack_api_key.strip()),
            "gmail": bool(self.gmail_readonly_token),
            "calendar": bool(self.calendar_readonly_token),
            "google_oauth": bool(
                self.google_client_id.strip() and self.google_client_secret.strip()
            ) or (self.data_dir / ".google-client.enc").is_file(),
        }


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    public_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if (
        settings.careeros_env == "production"
        and (public_url.endswith(".onrender.com") or os.getenv("RENDER") == "true")
        and "careeros_jobs_only" not in settings.model_fields_set
    ):
        settings.careeros_jobs_only = True
    if (
        settings.careeros_env == "production"
        and public_url.startswith("https://")
        and "google_redirect_uri" not in settings.model_fields_set
    ):
        settings.google_redirect_uri = public_url + "/api/integrations/google/callback"
    settings.ensure_directories()
    return settings
