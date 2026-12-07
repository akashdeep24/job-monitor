"""Discover publicly indexed LinkedIn hiring posts via a search provider.

No LinkedIn login, browser session, or account action is used.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime

from app.config import SearchProfile
from app.schemas.job import RawOpportunity
from app.services.search_service import SearchHit, SearchProvider, SearchProviderError, build_queries

logger = logging.getLogger(__name__)

_POST_URL = re.compile(r"linkedin\.com/(?:posts/|feed/update/)", re.IGNORECASE)
_AUTHOR_SLUG = re.compile(r"linkedin\.com/posts/([^/?#]+)", re.IGNORECASE)
_COMPANY_HIRING = re.compile(
    r"([A-Z][A-Za-z0-9&.'’\-]{1,40}(?:\s+[A-Z][A-Za-z0-9&.'’\-]{1,40}){0,4})\s+is\s+hiring\b"
)
_COMPANY_AT = re.compile(
    r"\bat\s+([A-Z][A-Za-z0-9&.'’\-]{1,40}(?:\s+[A-Z][A-Za-z0-9&.'’\-]{1,40}){0,3})\b"
)


class HiringPostsMonitor:
    def __init__(self, provider: SearchProvider, profile: SearchProfile, max_queries: int):
        self.provider = provider
        self.profile = profile
        self.max_queries = max_queries

    def discover(self) -> tuple[list[RawOpportunity], dict[str, int]]:
        stats = {"queries_run": 0, "search_failures": 0, "discovered": 0}
        drafts: list[RawOpportunity] = []
        seen: set[str] = set()
        queries = build_queries(self.profile, self.max_queries)
        for query in queries:
            try:
                hits = self.provider.search(query)
            except SearchProviderError:
                stats["search_failures"] += 1
                logger.exception("search_query_failed query=%r", query)
                continue
            except Exception:
                stats["search_failures"] += 1
                logger.exception("search_query_failed query=%r", query)
                continue
            stats["queries_run"] += 1
            logger.info("search_query query=%r results=%s", query, len(hits))
            for hit in hits:
                draft = extract_post(hit)
                if draft is None or draft.url in seen:
                    continue
                seen.add(draft.url)
                drafts.append(draft)
        stats["discovered"] = len(drafts)
        logger.info(
            "hiring_posts_discovered count=%s queries=%s failures=%s",
            stats["discovered"],
            stats["queries_run"],
            stats["search_failures"],
        )
        return drafts, stats


def extract_post(hit: SearchHit) -> RawOpportunity | None:
    if not hit.url or not _POST_URL.search(hit.url):
        return None
    url = normalize_post_url(hit.url)
    snippet = (hit.snippet or "").strip() or None
    title = _clean_title(hit.title) if hit.title else None
    return RawOpportunity(
        source="linkedin_post",
        url=url,
        title=title,
        company=_extract_company(hit.title, snippet),
        location=None,
        experience=None,
        description=snippet[:4000] if snippet else None,
        author=_extract_author(url),
        published_at=hit.published_at if isinstance(hit.published_at, datetime) else None,
    )


def normalize_post_url(url: str) -> str:
    from urllib.parse import urlparse

    parsed = urlparse(url.strip())
    path = parsed.path.rstrip("/")
    return f"https://www.linkedin.com{path}"


def _clean_title(title: str) -> str | None:
    cleaned = re.sub(r"\s*\|\s*LinkedIn\s*$", "", title, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned or None


def _extract_author(url: str) -> str | None:
    match = _AUTHOR_SLUG.search(url)
    if not match:
        return None
    slug = match.group(1).split("_", 1)[0]
    parts = [part for part in slug.split("-") if part]
    if not 2 <= len(parts) <= 4:
        return None
    if not all(part.isalpha() for part in parts):
        return None
    return " ".join(part.capitalize() for part in parts)


def _extract_company(title: str, snippet: str | None) -> str | None:
    text = " ".join(part for part in (title, snippet) if part)
    match = _COMPANY_HIRING.search(text)
    if match:
        return _trim_company(match.group(1))
    match = _COMPANY_AT.search(text)
    if match:
        return _trim_company(match.group(1))
    return None


def _trim_company(value: str) -> str | None:
    company = re.sub(r"\s+", " ", value).strip(" .,")
    if len(company) < 2 or len(company) > 80:
        return None
    blocked = {"we", "i", "our", "the", "a", "an", "linkedin", "hiring"}
    if company.lower() in blocked:
        return None
    return company
