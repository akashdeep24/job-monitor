"""Pydantic schemas and the raw opportunity draft passed between modules."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RawOpportunity:
    """Fields extracted from a search hit or an alert email. Missing values stay None."""

    def __init__(
        self,
        source: Literal["linkedin_post", "linkedin_job"],
        url: str,
        title: str | None = None,
        company: str | None = None,
        location: str | None = None,
        experience: str | None = None,
        description: str | None = None,
        author: str | None = None,
        published_at: datetime | None = None,
    ):
        self.source = source
        self.url = url
        self.title = title
        self.company = company
        self.location = location
        self.experience = experience
        self.description = description
        self.author = author
        self.published_at = published_at


class OpportunityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    url: str
    title: str | None
    company: str | None
    location: str | None
    experience: str | None
    description: str | None
    author: str | None
    published_at: datetime | None
    discovered_at: datetime
    notification_sent: bool
    notification_sent_at: datetime | None


class OpportunityList(BaseModel):
    items: list[OpportunityRead]
    page: int
    page_size: int
    total: int


class HealthResponse(BaseModel):
    status: str
    environment: str
    scheduler_running: bool


class ConfigResponse(BaseModel):
    environment: str
    timezone: str
    search_provider: str
    search_interval_hours: int
    min_experience: int
    max_experience: int
    excluded_locations: list[str]
    remote_enabled: bool
    job_titles: list[str]
    search_phrases: list[str]
    location_keywords: list[str]


class MonitorRunResponse(BaseModel):
    skipped: bool = False
    queries_run: int = 0
    search_failures: int = 0
    discovered: int = 0
    relevant: int = 0
    duplicates_skipped: int = 0
    notifications_sent: int = 0
    notification_failures: int = 0
    emails_processed: int = 0
    email_failures: int = 0


class EmailIngestRequest(BaseModel):
    subject: str = ""
    body: str = Field(min_length=1, max_length=500_000)
    received_at: datetime | None = None


class EmailIngestResponse(BaseModel):
    id: int
    stored: bool = True
    notifications_sent: int = 0
    deferred: bool = False
