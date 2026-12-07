"""Telegram Bot API notifications."""

from __future__ import annotations

import logging
from typing import Protocol

import httpx

logger = logging.getLogger(__name__)


class Notifier(Protocol):
    def send(self, text: str) -> bool:
        """Return True only after Telegram accepts the message."""


def format_opportunity_message(
    source: str,
    title: str | None,
    company: str | None,
    experience: str | None,
    location: str | None,
    author: str | None,
    url: str,
) -> str:
    if source == "linkedin_post":
        heading = "NEW LINKEDIN HIRING POST"
        source_label = "LinkedIn Posts"
    else:
        heading = "NEW LINKEDIN JOB"
        source_label = "LinkedIn Jobs"

    lines = [
        heading,
        "",
        f"Role: {title or 'Unknown'}",
        f"Company: {company or 'Unknown'}",
        f"Experience: {_experience_label(experience)}",
        f"Location: {_location_label(location)}",
    ]
    if source == "linkedin_post":
        lines.append(f"Posted by: {author or 'Unknown'}")
    lines.extend(["", f"Source: {source_label}", "", f"Link: {url}"])
    return "\n".join(lines)


def _experience_label(value: str | None) -> str:
    if not value or value == "unspecified":
        return "Unspecified"
    return value


def _location_label(value: str | None) -> str:
    if not value or value == "unknown":
        return "Unknown"
    return value


class TelegramService:
    def __init__(self, token: str, chat_id: str):
        self.token = token.strip()
        self.chat_id = chat_id.strip()

    def send(self, text: str) -> bool:
        if not self.token or not self.chat_id:
            logger.error("telegram_not_configured")
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        try:
            response = httpx.post(
                url,
                json={"chat_id": self.chat_id, "text": text},
                timeout=20.0,
            )
            response.raise_for_status()
            body = response.json()
        except httpx.HTTPError:
            logger.exception("telegram_request_failed")
            return False
        except ValueError:
            logger.error("telegram_invalid_response")
            return False
        if not body.get("ok"):
            logger.error("telegram_rejected")
            return False
        return True
