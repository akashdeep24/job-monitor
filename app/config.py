"""Environment configuration and the editable search profile."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    timezone: str = "Asia/Kolkata"
    database_url: str = "sqlite:///./job_monitor.db"

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    search_provider: str = "brave"
    search_provider_api_key: str = ""
    search_freshness: str = "pw"
    search_country: str = "IN"
    max_search_queries: int = 24

    min_experience: int = 3
    max_experience: int = 6
    search_interval_hours: int = 1
    excluded_locations: str = "Gurgaon,Gurugram"
    remote_enabled: bool = True

    scheduler_enabled: bool = True
    scheduler_lock_path: str = "/tmp/job-monitor-scheduler.lock"
    search_settings_path: str = "search_settings.json"

    host: str = "0.0.0.0"
    port: int = 8000

    def excluded_location_names(self) -> list[str]:
        return [part.strip() for part in self.excluded_locations.split(",") if part.strip()]

    def resolved_database_url(self) -> str:
        return resolve_sqlite_url(self.database_url)

    def resolved_search_settings_path(self) -> Path:
        path = Path(self.search_settings_path)
        if path.is_absolute():
            return path
        return PROJECT_ROOT / path


def resolve_sqlite_url(url: str) -> str:
    prefix = "sqlite:///"
    if not url.startswith(prefix):
        return url
    raw = url[len(prefix) :]
    if raw in {"", ":memory:"}:
        return url
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return f"sqlite:///{path}"


@dataclass(frozen=True)
class SearchProfile:
    job_titles: list[str]
    search_phrases: list[str]
    hiring_intents: list[str]
    location_keywords: list[str]


def load_search_profile(path: Path) -> SearchProfile:
    data = json.loads(path.read_text(encoding="utf-8"))
    titles = [item.strip() for item in data.get("job_titles", []) if str(item).strip()]
    phrases = [item.strip() for item in data.get("search_phrases", []) if str(item).strip()]
    intents = [item.strip() for item in data.get("hiring_intents", []) if str(item).strip()]
    locations = [item.strip() for item in data.get("location_keywords", []) if str(item).strip()]
    if not intents:
        intents = ["hiring", "looking for", "we are hiring"]
    if not titles:
        raise ValueError(f"No job titles configured in {path}")
    return SearchProfile(
        job_titles=titles,
        search_phrases=phrases,
        hiring_intents=intents,
        location_keywords=locations,
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_search_profile(settings: Settings | None = None) -> SearchProfile:
    active = settings or get_settings()
    return load_search_profile(active.resolved_search_settings_path())
