from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app, run_alembic_migrations
from app.persistence.database import init_engine


@pytest.fixture()
def test_db_url(tmp_path: Path) -> str:
    db_file = tmp_path / "autocore_test.db"
    return f"sqlite:///{db_file.as_posix()}"


@pytest.fixture()
def client(test_db_url: str, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("AUTOCORE_DATABASE_URL", test_db_url)
    monkeypatch.setenv("AUTOCORE_LLM_PROVIDER", "disabled")
    monkeypatch.setenv("AUTOCORE_STT_ENABLED", "false")
    monkeypatch.setenv("AUTOCORE_RATE_LIMIT_PER_MINUTE", "1000")
    get_settings.cache_clear()

    settings = Settings(
        database_url=test_db_url,
        llm_provider="disabled",
        stt_enabled=False,
        rate_limit_per_minute=1000,
    )
    init_engine(test_db_url)
    run_alembic_migrations(test_db_url)
    app = create_app(settings)
    with TestClient(app) as tc:
        yield tc

    get_settings.cache_clear()
