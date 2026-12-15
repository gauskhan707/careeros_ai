"""Pytest fixtures providing isolated temporary SQLite databases and test clients."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from careeros.config import get_settings
from careeros.db.base import Base, reset_db_engine
from careeros.main import create_app


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    db_path = tmp_path / "test_careeros.db"
    data_dir = tmp_path / "data"
    monkeypatch.setenv("CAREEROS_DATABASE_URL", f"sqlite:///{db_path.as_posix()}")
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
