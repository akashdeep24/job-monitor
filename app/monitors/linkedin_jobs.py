"""Parse LinkedIn job-alert emails. Fetching mail (Gmail API or IMAP) stays outside this module."""

from __future__ import annotations

import html
import logging
import re

from app.schemas.job import RawOpportunity

logger = logging.getLogger(__name__)

_JOB_URL = re.compile(
    r"https?://(?:[\w.-]+\.)?linkedin\.com/(?:comm/)?jobs/view/(\d+)",
    re.IGNORECASE,
)
_SKIP_LINE = re.compile(
    r"^(promoted|easy apply|view job.*|see .*jobs.*|your job alert.*|\d+\s+new jobs.*|"
    r"this alert was generated.*|unsubscribe.*|manage alerts.*|linkedin)$",
    re.IGNORECASE,
)


class LinkedInJobsMonitor:
    """Turn an already fetched alert email into job drafts. It does not open LinkedIn."""

    def parse_email(self, subject: str, body: str) -> list[RawOpportunity]:
        text = html_to_text(body or "")
        if subject:
            text = f"{subject}\n{text}"
        lines = [line.strip() for line in text.splitlines()]
        drafts: list[RawOpportunity] = []
        seen: set[str] = set()
        for index, line in enumerate(lines):
            match = _JOB_URL.search(line)
            if not match:
                continue
            url = f"https://www.linkedin.com/jobs/view/{match.group(1)}"
            if url in seen:
                continue
            seen.add(url)
            block_lines = _preceding_block(lines, index)
            title, company, location = _read_block(block_lines)
            description = "\n".join(block_lines).strip() or None
            drafts.append(
                RawOpportunity(
                    source="linkedin_job",
                    url=url,
                    title=title,
                    company=company,
                    location=location,
                    experience=None,
                    description=description,
                    author=None,
                    published_at=None,
                )
            )
        logger.info("job_alert_parsed jobs=%s", len(drafts))
        return drafts


def html_to_text(body: str) -> str:
    text = body.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(?:p|div|tr|li|h[1-6])>", "\n", text)
    text = _ANCHOR.sub(_anchor_to_url, text)
    text = _HREF.sub(lambda match: f"\n{html.unescape(match.group(1))}\n", text)
    text = re.sub(r"(?is)<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


_ANCHOR = re.compile(r"(?is)<a\b.*?</a>")
_HREF = re.compile(r"""(?is)\bhref\s*=\s*["']([^"']+)["']""")


def _anchor_to_url(match: re.Match[str]) -> str:
    href = _HREF.search(match.group(0))
    if href is None:
        return "\n"
    return f"\n{html.unescape(href.group(1))}\n"


def _preceding_block(lines: list[str], url_index: int) -> list[str]:
    collected: list[str] = []
    cursor = url_index - 1
    while cursor >= 0:
        line = lines[cursor].strip()
        if _JOB_URL.search(line):
            break
        if line and not _SKIP_LINE.match(line) and "linkedin.com/jobs/view" not in line.lower():
            collected.append(line)
            if len(collected) >= 6:
                break
        cursor -= 1
    collected.reverse()
    return collected[-4:]


def _read_block(lines: list[str]) -> tuple[str | None, str | None, str | None]:
    meaningful = [line for line in lines if line and not _SKIP_LINE.match(line)]
    meaningful = meaningful[-3:]
    title = meaningful[0] if len(meaningful) >= 1 else None
    company = meaningful[1] if len(meaningful) >= 2 else None
    location = meaningful[2] if len(meaningful) >= 3 else None
    return _short(title), _short(company), _short(location)


def _short(value: str | None, limit: int = 200) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip(" -|")
    if not cleaned or cleaned.lower().startswith("http"):
        return None
    return cleaned[:limit]
