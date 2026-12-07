"""Public-web search for indexed LinkedIn posts.

This client calls a search API. It does not log in to LinkedIn or drive a browser.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import httpx

from app.config import SearchProfile

logger = logging.getLogger(__name__)

BRAVE_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"


@dataclass(frozen=True)
class SearchHit:
    url: str
    title: str
    snippet: str
    published_at: datetime | None = None


class SearchProvider(Protocol):
    def search(self, query: str) -> list[SearchHit]:
        """Return public search hits for one query."""


class SearchProviderError(Exception):
    """A single query failed. Callers should continue with the remaining queries."""


class BraveSearchProvider:
    def __init__(self, api_key: str, freshness: str = "pw", country: str = "IN", count: int = 10):
        self.api_key = api_key
        self.freshness = freshness
        self.country = country
        self.count = count

    def search(self, query: str) -> list[SearchHit]:
        if not self.api_key:
            raise SearchProviderError("search provider API key is not configured")
        try:
            response = httpx.get(
                BRAVE_ENDPOINT,
                params={
                    "q": query,
                    "count": self.count,
                    "freshness": self.freshness,
                    "country": self.country,
                    "search_lang": "en",
                },
                headers={
                    "Accept": "application/json",
                    "X-Subscription-Token": self.api_key,
                },
                timeout=30.0,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            raise SearchProviderError(str(exc)) from exc
        except ValueError as exc:
            raise SearchProviderError("search provider returned invalid JSON") from exc

        hits: list[SearchHit] = []
        for item in (payload.get("web") or {}).get("results") or []:
            url = (item.get("url") or "").strip()
            if not url:
                continue
            hits.append(
                SearchHit(
                    url=url,
                    title=(item.get("title") or "").strip(),
                    snippet=(item.get("description") or "").strip(),
                    published_at=_parse_datetime(item.get("page_age")),
                )
            )
        return hits


def build_queries(profile: SearchProfile, limit: int) -> list[str]:
    """Build site-scoped queries from the configured titles, phrases, and intents."""
    queries: list[str] = []
    seen: set[str] = set()

    def add(query: str) -> None:
        if query not in seen:
            seen.add(query)
            queries.append(query)

    for phrase in profile.search_phrases:
        add(f"site:linkedin.com/posts {_quote(phrase)}")
    for title in profile.job_titles:
        for intent in profile.hiring_intents:
            add(f"site:linkedin.com/posts {_quote(intent)} {_quote(title)}")
    for title in profile.job_titles:
        add(f"site:linkedin.com/posts {_quote('hiring')} {_quote(title)} India")
    if limit < 1:
        return []
    return queries[:limit]


def _quote(value: str) -> str:
    cleaned = value.replace('"', "").strip()
    return f'"{cleaned}"'


def _parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    if not re.match(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None
