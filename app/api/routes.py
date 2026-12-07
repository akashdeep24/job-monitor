"""HTTP endpoints. Secrets are never returned."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.config import get_search_profile, get_settings
from app.database.database import get_db
from app.database.repository import EmailRepository, OpportunityRepository
from app.scheduler.jobs import process_inbound_emails, run_discovery_cycle, scheduler_is_running
from app.schemas.job import (
    ConfigResponse,
    EmailIngestRequest,
    EmailIngestResponse,
    HealthResponse,
    MonitorRunResponse,
    OpportunityList,
    OpportunityRead,
)

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        environment=settings.app_env,
        scheduler_running=scheduler_is_running(),
    )


@router.get("/opportunities", response_model=OpportunityList)
def list_opportunities(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> OpportunityList:
    rows, total = OpportunityRepository(db).list_page((page - 1) * page_size, page_size)
    return OpportunityList(
        items=[OpportunityRead.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityRead)
def get_opportunity(opportunity_id: int, db: Session = Depends(get_db)) -> OpportunityRead:
    row = OpportunityRepository(db).get(opportunity_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return OpportunityRead.model_validate(row)


@router.post("/monitor/run", response_model=MonitorRunResponse)
def monitor_run(db: Session = Depends(get_db)) -> MonitorRunResponse:
    return MonitorRunResponse(**run_discovery_cycle(session=db))


@router.get("/config", response_model=ConfigResponse)
def read_config() -> ConfigResponse:
    settings = get_settings()
    profile = get_search_profile(settings)
    return ConfigResponse(
        environment=settings.app_env,
        timezone=settings.timezone,
        search_provider=settings.search_provider,
        search_interval_hours=settings.search_interval_hours,
        min_experience=settings.min_experience,
        max_experience=settings.max_experience,
        excluded_locations=settings.excluded_location_names(),
        remote_enabled=settings.remote_enabled,
        job_titles=profile.job_titles,
        search_phrases=profile.search_phrases,
        location_keywords=profile.location_keywords,
    )


@router.post("/alerts/ingest", response_model=EmailIngestResponse)
def ingest_alert(payload: EmailIngestRequest, db: Session = Depends(get_db)) -> EmailIngestResponse:
    """Accept a parsed LinkedIn job-alert email. Gmail API delivery can call this later."""
    row = EmailRepository(db).add(payload.subject, payload.body, payload.received_at)
    stats = process_inbound_emails(session=db)
    return EmailIngestResponse(
        id=row.id,
        stored=True,
        notifications_sent=stats["notifications_sent"],
        deferred=stats["skipped"],
    )
