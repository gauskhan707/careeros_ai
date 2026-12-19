"""Pytest fixtures providing isolated temporary SQLite databases and test clients."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ["CAREEROS_DISABLE_DOTENV"] = "1"

from careeros.config import get_settings
from careeros.db.base import Base, reset_db_engine
from careeros.main import create_app

_SENSITIVE_ENV_VARS = (
    "TAVILY_API_KEY",
    "BRAVE_SEARCH_API_KEY",
    "CAREEROS_BRAVE_MAX_COST_PER_REQUEST_USD",
    "EXA_API_KEY",
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
    "JSEARCH_API_KEY",
    "THEIRSTACK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GMAIL_READONLY_TOKEN",
    "CALENDAR_READONLY_TOKEN",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "JOOBLE_API_KEY",
    "USAJOBS_API_KEY",
    "USAJOBS_USER_AGENT",
    "NORWAY_NAV_TOKEN",
    "REED_API_KEY",
    "INTERNATIONAL_DISCOVERY_ENABLED",
    "CAREEROS_SECRET_KEY",
    "CAREEROS_INCREMENTAL_ENABLED",
)


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db_path = tmp_path / "test_careeros.db"
    data_dir = tmp_path / "data"
    monkeypatch.setenv("CAREEROS_DISABLE_DOTENV", "1")
    for var in _SENSITIVE_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("CAREEROS_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("CAREEROS_AUTH_TOKEN", "")
    monkeypatch.setenv("CAREEROS_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("CAREEROS_MAX_MONTHLY_USD_BUDGET", "0.0")
    get_settings.cache_clear()
    settings = get_settings()
    settings.data_dir = data_dir
    settings.ensure_directories()

    engine = reset_db_engine(f"sqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(bind=engine)
    yield tmp_path
    engine.dispose()
    get_settings.cache_clear()


@pytest.fixture()
def client(isolated_env: Path) -> Generator[TestClient, None, None]:
    app = create_app()
    with TestClient(app) as tc:
        yield tc
