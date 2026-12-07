"""Telegram formatting and delivery retry."""

from app.database.models import Opportunity
from app.scheduler.jobs import run_discovery_cycle
from app.services.search_service import SearchHit
from app.services.telegram_service import format_opportunity_message

from tests.helpers import sample_settings
from tests.test_deduplication import FakeTelegram, ScriptedProvider


def test_hiring_post_message_layout():
    text = format_opportunity_message(
        source="linkedin_post",
        title="React Native Developer",
        company="ABC Technologies",
        experience="3–5 years",
        location="Bangalore",
        author="Hiring Manager",
        url="https://www.linkedin.com/posts/example",
    )
    assert text == (
        "NEW LINKEDIN HIRING POST\n"
        "\n"
        "Role: React Native Developer\n"
        "Company: ABC Technologies\n"
        "Experience: 3–5 years\n"
        "Location: Bangalore\n"
        "Posted by: Hiring Manager\n"
        "\n"
        "Source: LinkedIn Posts\n"
        "\n"
        "Link: https://www.linkedin.com/posts/example"
    )


def test_job_message_layout_and_unknown_fields():
    text = format_opportunity_message(
        source="linkedin_job",
        title=None,
        company=None,
        experience="unspecified",
        location="unknown",
        author=None,
        url="https://www.linkedin.com/jobs/view/example",
    )
    assert text.startswith("NEW LINKEDIN JOB\n")
    assert "Role: Unknown" in text
    assert "Company: Unknown" in text
    assert "Experience: Unspecified" in text
    assert "Location: Unknown" in text
    assert "Posted by" not in text
    assert "Source: LinkedIn Jobs" in text
    assert text.endswith("Link: https://www.linkedin.com/jobs/view/example")


def test_failed_notification_is_retried_and_then_not_sent_again(db_session):
    provider = ScriptedProvider(
        [
            SearchHit(
                url="https://www.linkedin.com/posts/jane-doe_one",
                title="Hiring Python Developer",
                snippet="Hiring a Python Developer in Pune. 4 years experience.",
            ),
            SearchHit(
                url="https://www.linkedin.com/posts/john-smith_two",
                title="Hiring Django Developer",
                snippet="Hiring a Django Developer in Mumbai. 5 years experience.",
            ),
        ]
    )
    telegram = FakeTelegram(fail_next=1)
    settings = sample_settings()

    first = run_discovery_cycle(db_session, provider=provider, telegram=telegram, settings=settings)
    assert first["notification_failures"] == 1
    assert first["notifications_sent"] == 1
    assert len(telegram.messages) == 1

    pending = db_session.query(Opportunity).filter_by(notification_sent=False).all()
    delivered = db_session.query(Opportunity).filter_by(notification_sent=True).all()
    assert len(pending) == 1
    assert len(delivered) == 1
    assert delivered[0].notification_sent_at is not None

    second = run_discovery_cycle(db_session, provider=provider, telegram=telegram, settings=settings)
    assert second["notifications_sent"] == 1
    assert second["duplicates_skipped"] == 1
    assert len(telegram.messages) == 2
    assert db_session.query(Opportunity).filter_by(notification_sent=False).count() == 0

    third = run_discovery_cycle(db_session, provider=provider, telegram=telegram, settings=settings)
    assert third["notifications_sent"] == 0
    assert third["duplicates_skipped"] == 2
    assert len(telegram.messages) == 2


def test_gurgaon_job_alert_is_not_notified(db_session):
    from app.database.repository import EmailRepository

    EmailRepository(db_session).add(
        "jobs",
        """
        Python Developer
        Gurgaon Labs
        Gurgaon, Haryana, India
        https://www.linkedin.com/jobs/view/2222222222

        Python Developer
        Pune Labs
        Pune, Maharashtra, India
        https://www.linkedin.com/jobs/view/3333333333
        """,
        None,
    )
    telegram = FakeTelegram()
    stats = run_discovery_cycle(
        db_session,
        provider=ScriptedProvider([]),
        telegram=telegram,
        settings=sample_settings(),
    )
    urls = {row.url for row in db_session.query(Opportunity).all()}
    assert "https://www.linkedin.com/jobs/view/2222222222" not in urls
    assert "https://www.linkedin.com/jobs/view/3333333333" in urls
    assert stats["notifications_sent"] == 1
    assert "NEW LINKEDIN JOB" in telegram.messages[0]
    assert "Pune" in telegram.messages[0]
