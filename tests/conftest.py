"""Test environment. Values here override a developer .env file."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_DB = ROOT / "tests" / "_test_app.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""
os.environ["SEARCH_PROVIDER_API_KEY"] = ""
os.environ["SEARCH_SETTINGS_PATH"] = str(ROOT / "search_settings.json")
os.environ["EXCLUDED_LOCATIONS"] = "Gurgaon,Gurugram"
os.environ["REMOTE_ENABLED"] = "true"
os.environ["MIN_EXPERIENCE"] = "3"
os.environ["MAX_EXPERIENCE"] = "6"
os.environ["APP_ENV"] = "test"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.models import Base


@pytest.fixture
def db_session(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'opp.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
