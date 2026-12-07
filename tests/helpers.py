"""Shared constructors for unit tests."""

from __future__ import annotations

from pathlib import Path

from app.config import SearchProfile, Settings

ROOT = Path(__file__).resolve().parents[1]


def sample_profile() -> SearchProfile:
    return SearchProfile(
        job_titles=[
            "React Native Developer",
            "Senior React Native Developer",
            "Python Developer",
            "Django Developer",
            "Backend Developer",
            "Python Backend Developer",
            "Full Stack Developer",
            "Mobile App Developer",
            "Mobile Application Engineer",
        ],
        search_phrases=["Hiring Python Developers"],
        hiring_intents=["hiring", "looking for"],
        location_keywords=["India", "Pune", "Bangalore"],
    )


def sample_settings(**overrides) -> Settings:
    values = {
        "min_experience": 3,
        "max_experience": 6,
        "excluded_locations": "Gurgaon",
        "remote_enabled": True,
        "scheduler_enabled": False,
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "search_provider_api_key": "",
        "search_settings_path": str(ROOT / "search_settings.json"),
        "max_search_queries": 4,
    }
    values.update(overrides)
    return Settings(**values)
