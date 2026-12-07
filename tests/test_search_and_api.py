"""Query generation, alert parsing, and the HTTP API."""

from app.monitors.hiring_posts import HiringPostsMonitor
from app.monitors.linkedin_jobs import LinkedInJobsMonitor
from app.scheduler.jobs import start_scheduler, stop_scheduler
from app.services.search_service import SearchHit, SearchProviderError, build_queries

from tests.helpers import sample_profile, sample_settings
from tests.test_deduplication import ScriptedProvider


def test_queries_are_built_from_the_search_profile():
    profile = sample_profile()
    queries = build_queries(profile, limit=10)
    assert queries
    assert all(query.startswith("site:linkedin.com/posts ") for query in queries)
    assert any("Hiring Python Developers" in query for query in queries)
    assert any("Python Developer" in query for query in queries)
    assert all("Java Developer" not in query for query in queries)

    other = build_queries(
        type(profile)(
            job_titles=["Django Developer"],
            search_phrases=["Django Developer Hiring"],
            hiring_intents=["hiring"],
            location_keywords=["India"],
        ),
        limit=10,
    )
    assert any("Django Developer Hiring" in query for query in other)
    assert all("React Native" not in query for query in other)


def test_a_failed_query_does_not_drop_later_results():
    provider = ScriptedProvider(
        [
            SearchHit(
                url="https://example.com/not-a-post",
                title="Ignore",
                snippet="Python Developer",
            ),
            SearchHit(
                url="https://www.linkedin.com/posts/jane-doe_role",
                title="We are hiring a Python Developer | LinkedIn",
                snippet="Python Developer in Indore. 4 years. ABC Technologies is hiring.",
            ),
        ],
        fail_first=True,
    )
    drafts, stats = HiringPostsMonitor(provider, sample_profile(), max_queries=4).discover()
    assert stats["search_failures"] == 1
    assert stats["queries_run"] >= 1
    assert len(drafts) == 1
    assert drafts[0].url == "https://www.linkedin.com/posts/jane-doe_role"
    assert drafts[0].author == "Jane Doe"
    assert drafts[0].company == "ABC Technologies"
    assert drafts[0].source == "linkedin_post"


def test_job_alert_email_extracts_each_listing():
    drafts = LinkedInJobsMonitor().parse_email(
        "5 new jobs for Python Developer",
        """
        <p>Python Backend Developer</p>
        <p>XYZ Technologies</p>
        <p>Remote – India</p>
        <a href="https://www.linkedin.com/comm/jobs/view/1234567890?trk=eml">View job</a>
        <p>Django Developer</p>
        <p>ABC Technologies</p>
        <p>Pune, Maharashtra, India</p>
        <p>https://www.linkedin.com/jobs/view/9876543210</p>
        """,
    )
    assert [draft.url for draft in drafts] == [
        "https://www.linkedin.com/jobs/view/1234567890",
        "https://www.linkedin.com/jobs/view/9876543210",
    ]
    assert drafts[0].title == "Python Backend Developer"
    assert drafts[0].company == "XYZ Technologies"
    assert drafts[0].location == "Remote – India"
    assert drafts[1].title == "Django Developer"
    assert drafts[1].location == "Pune, Maharashtra, India"


def test_health_config_and_manual_run(client):
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["scheduler_running"] is False

    config = client.get("/config")
    assert config.status_code == 200
    body = config.json()
    assert "React Native Developer" in body["job_titles"]
    assert "Gurgaon" in body["excluded_locations"]
    assert body["min_experience"] == 3
    assert body["max_experience"] == 6
    assert "telegram_bot_token" not in body
    assert "search_provider_api_key" not in body
    assert "api_key" not in config.text

    manual = client.post("/monitor/run")
    assert manual.status_code == 200
    assert manual.json()["search_failures"] == 1
    assert manual.json()["skipped"] is False

    missing = client.get("/opportunities/999999")
    assert missing.status_code == 404


def test_ingest_lists_noida_and_skips_gurgaon(client):
    accepted = client.post(
        "/alerts/ingest",
        json={
            "subject": "Python Developer alert",
            "body": """
            Python Developer
            Acme
            Noida, India
            https://www.linkedin.com/jobs/view/4242424242
            """,
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["stored"] is True

    rejected = client.post(
        "/alerts/ingest",
        json={
            "subject": "Python Developer alert",
            "body": """
            Python Developer
            Gurgaon Labs
            Gurgaon, Haryana
            https://www.linkedin.com/jobs/view/9990001112
            """,
        },
    )
    assert rejected.status_code == 200

    listed = client.get("/opportunities").json()
    urls = [item["url"] for item in listed["items"]]
    assert "https://www.linkedin.com/jobs/view/4242424242" in urls
    assert "https://www.linkedin.com/jobs/view/9990001112" not in urls
    saved = next(item for item in listed["items"] if item["url"].endswith("4242424242"))
    assert saved["notification_sent"] is False
    assert saved["location"] == "Noida"
    detail = client.get(f"/opportunities/{saved['id']}")
    assert detail.status_code == 200
    assert detail.json()["source"] == "linkedin_job"


def test_scheduler_runs_a_single_instance(tmp_path):
    settings = sample_settings(
        scheduler_enabled=True,
        scheduler_lock_path=str(tmp_path / "scheduler.lock"),
        search_interval_hours=1,
        timezone="Asia/Kolkata",
    )
    try:
        assert start_scheduler(settings) is True
        assert start_scheduler(settings) is False
        from app.scheduler import jobs

        job = jobs._scheduler.get_job("discovery_cycle")
        assert job.max_instances == 1
        assert job.coalesce is True
        assert jobs.scheduler_is_running()
    finally:
        stop_scheduler()
