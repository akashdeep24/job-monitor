"""Hourly discovery cycle. SQLite, not the scheduler, records what was already sent."""

from __future__ import annotations

import fcntl
import logging
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session

from app.config import Settings, get_search_profile, get_settings
from app.database.database import SessionLocal
from app.database.models import Opportunity
from app.database.repository import EmailRepository, OpportunityRepository, utcnow
from app.monitors.hiring_posts import HiringPostsMonitor, normalize_post_url
from app.monitors.linkedin_jobs import LinkedInJobsMonitor
from app.schemas.job import RawOpportunity
from app.services.filtering_service import FilterDecision, FilteringService
from app.services.search_service import BraveSearchProvider, SearchProvider
from app.services.telegram_service import Notifier, TelegramService, format_opportunity_message

logger = logging.getLogger(__name__)

_cycle_lock = threading.Lock()
_scheduler: BackgroundScheduler | None = None
_lock_handle = None


def canonical_opportunity_url(url: str) -> str:
    match = re.search(r"linkedin\.com/(?:comm/)?jobs/view/(\d+)", url, re.IGNORECASE)
    if match:
        return f"https://www.linkedin.com/jobs/view/{match.group(1)}"
    parsed = urlparse(url.strip())
    if "linkedin.com" in parsed.netloc.lower():
        return normalize_post_url(url)
    return url.split("#", 1)[0].split("?", 1)[0].rstrip("/")


def run_discovery_cycle(
    session: Session | None = None,
    provider: SearchProvider | None = None,
    telegram: Notifier | None = None,
    settings: Settings | None = None,
) -> dict:
    if not _cycle_lock.acquire(blocking=False):
        logger.info("cycle_skipped reason=already_running")
        return _empty_stats(skipped=True)
    try:
        return _execute_cycle(session=session, provider=provider, telegram=telegram, settings=settings)
    finally:
        _cycle_lock.release()


def process_inbound_emails(
    session: Session,
    telegram: Notifier | None = None,
    settings: Settings | None = None,
) -> dict:
    """Parse queued alert emails and notify. Used by the ingest endpoint."""
    if not _cycle_lock.acquire(blocking=False):
        logger.info("email_processing_deferred reason=already_running")
        return _empty_stats(skipped=True)
    try:
        active_settings = settings or get_settings()
        notifier = telegram or TelegramService(
            active_settings.telegram_bot_token,
            active_settings.telegram_chat_id,
        )
        filtering = FilteringService(get_search_profile(active_settings), active_settings)
        stats = _empty_stats()
        _process_emails(session, filtering, stats)
        _send_pending(session, notifier, stats)
        logger.info("email_processing_finished %s", _format_stats(stats))
        return stats
    finally:
        _cycle_lock.release()


def start_scheduler(settings: Settings | None = None) -> bool:
    global _scheduler
    active = settings or get_settings()
    if not active.scheduler_enabled:
        logger.info("scheduler_disabled")
        return False
    if _scheduler is not None and _scheduler.running:
        logger.info("scheduler_already_running")
        return False
    if not _acquire_process_lock(active.scheduler_lock_path):
        logger.warning("scheduler_not_started reason=lock_held path=%s", active.scheduler_lock_path)
        return False

    timezone = ZoneInfo(active.timezone)
    interval_hours = max(active.search_interval_hours, 1)
    first_run = datetime.now(timezone) + timedelta(hours=interval_hours)
    scheduler = BackgroundScheduler(timezone=timezone)
    scheduler.add_job(
        run_discovery_cycle,
        trigger=IntervalTrigger(hours=interval_hours, timezone=timezone),
        id="discovery_cycle",
        next_run_time=first_run,
        max_instances=1,
        coalesce=True,
        replace_existing=True,
        misfire_grace_time=3600,
    )
    scheduler.start()
    _scheduler = scheduler
    logger.info(
        "scheduler_started interval_hours=%s timezone=%s next_run=%s",
        interval_hours,
        active.timezone,
        first_run.isoformat(),
    )
    return True


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("scheduler_stopped")
    _release_process_lock()


def scheduler_is_running() -> bool:
    return _scheduler is not None and _scheduler.running


def _execute_cycle(
    session: Session | None,
    provider: SearchProvider | None,
    telegram: Notifier | None,
    settings: Settings | None,
) -> dict:
    active_settings = settings or get_settings()
    owns_session = session is None
    db = session or SessionLocal()
    stats = _empty_stats()
    logger.info("cycle_started")
    try:
        profile = get_search_profile(active_settings)
        filtering = FilteringService(profile, active_settings)
        search_provider = provider or BraveSearchProvider(
            api_key=active_settings.search_provider_api_key,
            freshness=active_settings.search_freshness,
            country=active_settings.search_country,
        )
        notifier = telegram or TelegramService(
            active_settings.telegram_bot_token,
            active_settings.telegram_chat_id,
        )

        if isinstance(search_provider, BraveSearchProvider) and not search_provider.api_key:
            stats["search_failures"] += 1
            logger.error("search_provider_not_configured")
        else:
            monitor = HiringPostsMonitor(search_provider, profile, active_settings.max_search_queries)
            drafts, discover_stats = monitor.discover()
            stats["queries_run"] = discover_stats["queries_run"]
            stats["search_failures"] += discover_stats["search_failures"]
            stats["discovered"] += discover_stats["discovered"]
            _save_relevant(db, filtering, drafts, stats)

        _process_emails(db, filtering, stats)
        _send_pending(db, notifier, stats)
        logger.info("cycle_finished %s", _format_stats(stats))
        return stats
    finally:
        if owns_session:
            db.close()


def _save_relevant(
    session: Session,
    filtering: FilteringService,
    drafts: list[RawOpportunity],
    stats: dict,
) -> None:
    repository = OpportunityRepository(session)
    for draft in drafts:
        decision = filtering.evaluate(draft)
        if not decision.accept:
            logger.info("opportunity_rejected url=%s reason=%s", draft.url, decision.reason)
            continue
        stats["relevant"] += 1
        outcome = _store_draft(repository, draft, decision)
        if outcome == "duplicate":
            stats["duplicates_skipped"] += 1
            logger.info("duplicate_skipped url=%s", draft.url)


def _store_draft(
    repository: OpportunityRepository,
    draft: RawOpportunity,
    decision: FilterDecision,
) -> str:
    url = canonical_opportunity_url(draft.url)
    existing = repository.get_by_url(url)
    if existing is not None:
        return "duplicate" if existing.notification_sent else "pending"
    opportunity = Opportunity(
        source=draft.source,
        url=url,
        title=decision.title,
        company=draft.company,
        location=decision.location,
        experience=decision.experience,
        description=draft.description,
        author=draft.author,
        published_at=draft.published_at,
        discovered_at=utcnow(),
        notification_sent=False,
    )
    saved = repository.add(opportunity)
    if saved is not None:
        return "created"
    existing = repository.get_by_url(url)
    if existing is not None and existing.notification_sent:
        return "duplicate"
    return "pending"


def _process_emails(session: Session, filtering: FilteringService, stats: dict) -> None:
    emails = EmailRepository(session)
    monitor = LinkedInJobsMonitor()
    for email in emails.pending():
        try:
            drafts = monitor.parse_email(email.subject, email.body)
            stats["discovered"] += len(drafts)
            _save_relevant(session, filtering, drafts, stats)
            emails.mark_processed(email)
            stats["emails_processed"] += 1
            logger.info("email_processed id=%s jobs=%s", email.id, len(drafts))
        except Exception as exc:
            stats["email_failures"] += 1
            logger.exception("email_processing_failed id=%s", email.id)
            emails.mark_failed(email, str(exc))


def _send_pending(session: Session, telegram: Notifier, stats: dict) -> None:
    repository = OpportunityRepository(session)
    for opportunity in repository.pending_notifications():
        message = format_opportunity_message(
            source=opportunity.source,
            title=opportunity.title,
            company=opportunity.company,
            experience=opportunity.experience,
            location=opportunity.location,
            author=opportunity.author,
            url=opportunity.url,
        )
        try:
            delivered = telegram.send(message)
        except Exception:
            delivered = False
            logger.exception("notification_failed id=%s", opportunity.id)
        if delivered:
            repository.mark_notified(opportunity)
            stats["notifications_sent"] += 1
            logger.info("notification_sent id=%s url=%s", opportunity.id, opportunity.url)
        else:
            stats["notification_failures"] += 1
            logger.error("notification_not_delivered id=%s url=%s", opportunity.id, opportunity.url)


def _empty_stats(skipped: bool = False) -> dict:
    return {
        "skipped": skipped,
        "queries_run": 0,
        "search_failures": 0,
        "discovered": 0,
        "relevant": 0,
        "duplicates_skipped": 0,
        "notifications_sent": 0,
        "notification_failures": 0,
        "emails_processed": 0,
        "email_failures": 0,
    }


def _format_stats(stats: dict) -> str:
    return (
        f"queries={stats['queries_run']} search_failures={stats['search_failures']} "
        f"discovered={stats['discovered']} relevant={stats['relevant']} "
        f"duplicates={stats['duplicates_skipped']} sent={stats['notifications_sent']} "
        f"notification_failures={stats['notification_failures']} "
        f"emails={stats['emails_processed']} email_failures={stats['email_failures']}"
    )


def _acquire_process_lock(path: str) -> bool:
    global _lock_handle
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return False
    _lock_handle = handle
    return True


def _release_process_lock() -> None:
    global _lock_handle
    if _lock_handle is None:
        return
    fcntl.flock(_lock_handle.fileno(), fcntl.LOCK_UN)
    _lock_handle.close()
    _lock_handle = None
