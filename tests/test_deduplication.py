"""Duplicate URLs are stored once and are not notified again after a restart."""

from app.database.models import Opportunity
from app.database.repository import EmailRepository
from app.scheduler.jobs import canonical_opportunity_url, run_discovery_cycle
from app.services.search_service import SearchHit, SearchProviderError

from tests.helpers import sample_settings


class ScriptedProvider:
    def __init__(self, hits: list[SearchHit], fail_first: bool = False):
        self.hits = hits
        self.fail_first = fail_first
        self.calls = 0

    def search(self, query: str) -> list[SearchHit]:
        self.calls += 1
        if self.fail_first and self.calls == 1:
            raise SearchProviderError("temporary outage")
        return list(self.hits)


class FakeTelegram:
    def __init__(self, fail_next: int = 0):
        self.fail_next = fail_next
        self.messages: list[str] = []

    def send(self, text: str) -> bool:
        if self.fail_next:
            self.fail_next -= 1
            return False
        self.messages.append(text)
        return True


def _hits() -> list[SearchHit]:
    return [
        SearchHit(
            url="https://www.linkedin.com/posts/jane-doe_hiring-python?utm_source=share",
            title="Jane Doe on LinkedIn: We are hiring",
            snippet="We are hiring a Python Developer in Pune. 4 years experience.",
        ),
        SearchHit(
            url="https://www.linkedin.com/posts/john-smith_django-role",
            title="Hiring",
            snippet="Django Developer opening in Hyderabad. Experience: 5 years.",
        ),
    ]


def test_tracking_parameters_do_not_create_a_second_opportunity(db_session):
    provider = ScriptedProvider(_hits())
    telegram = FakeTelegram()
    settings = sample_settings()

    first = run_discovery_cycle(db_session, provider=provider, telegram=telegram, settings=settings)
    second = run_discovery_cycle(db_session, provider=provider, telegram=telegram, settings=settings)

    rows = db_session.query(Opportunity).all()
    assert first["notifications_sent"] == 2
    assert first["relevant"] == 2
    assert second["duplicates_skipped"] == 2
    assert second["notifications_sent"] == 0
    assert len(rows) == 2
    assert len(telegram.messages) == 2
    assert all(row.notification_sent for row in rows)
    assert {row.url for row in rows} == {
        "https://www.linkedin.com/posts/jane-doe_hiring-python",
        "https://www.linkedin.com/posts/john-smith_django-role",
    }


def test_one_failed_search_does_not_stop_the_remaining_queries(db_session):
    provider = ScriptedProvider(_hits(), fail_first=True)
    telegram = FakeTelegram()
    stats = run_discovery_cycle(
        db_session,
        provider=provider,
        telegram=telegram,
        settings=sample_settings(),
    )
    assert provider.calls >= 2
    assert stats["search_failures"] == 1
    assert stats["queries_run"] >= 1
    assert stats["notifications_sent"] == 2


def test_canonical_job_url_ignores_tracking_and_comm_prefix():
    assert (
        canonical_opportunity_url(
            "https://www.linkedin.com/comm/jobs/view/1234567890?trk=eml&ref=alert"
        )
        == "https://www.linkedin.com/jobs/view/1234567890"
    )


def test_same_job_url_from_two_emails_is_stored_once(db_session):
    body = """
    Python Backend Developer
    XYZ Technologies
    Remote – India
    https://www.linkedin.com/comm/jobs/view/1234567890?trk=eml
    """
    emails = EmailRepository(db_session)
    emails.add("alert", body, None)
    telegram = FakeTelegram()
    settings = sample_settings()
    first = run_discovery_cycle(
        db_session,
        provider=ScriptedProvider([]),
        telegram=telegram,
        settings=settings,
    )
    emails.add("alert again", body.replace("/comm", ""), None)
    second = run_discovery_cycle(
        db_session,
        provider=ScriptedProvider([]),
        telegram=telegram,
        settings=settings,
    )
    rows = db_session.query(Opportunity).all()
    assert first["notifications_sent"] == 1
    assert second["duplicates_skipped"] == 1
    assert len(rows) == 1
    assert rows[0].url == "https://www.linkedin.com/jobs/view/1234567890"
    assert rows[0].company == "XYZ Technologies"
    assert len(telegram.messages) == 1
