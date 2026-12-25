from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client

from secondshift.connections.execution import choose_execution
from secondshift.connections.models import AgentConnection, Connection
from secondshift.connections.tests.fixtures import offer_agents
from secondshift.gateway.models import ModelUsage
from secondshift.jobs.models import Job
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.scheduling import occurrences
from secondshift.jobs.tests.plans import stored_plan
from secondshift.jobs.tests.test_planner import create_job
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runs.constants import RunStart
from secondshift.runs.models import Run
from secondshift.runs.reporting.spend import (
    ForecastBasis,
    JobForecast,
    SpendScope,
    spend_report,
)
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.dao import workspace_owner

# Thursday 10 December, so 21 days and 12 hours of the month are left.
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def job(db: object, settings: Any) -> Job:
    settings.TIME_ZONE = "UTC"
    job = create_job(db)
    job.repository.enabled = True
    job.repository.save(update_fields=["enabled"])
    job.cron = "0 9 * * *"
    job.timezone = "UTC"
    job.enabled = True
    job.save()
    return job


def add_run(
    job: Job,
    at: datetime,
    cost: str | None = "0.50",
    started_by: RunStart = RunStart.SCHEDULE,
    status: str = Run.Status.SUCCEEDED,
) -> Run:
    """A finished run of the job with one request on its model connection."""
    run = make_run(
        job,
        started_by=started_by,
        commit_sha="abc",
        scheduled_for=at,
        status=status,
        execution_plan=build_execution_plan(job).stored(),
    )
    Run.objects.filter(pk=run.pk).update(created_at=at)
    connection = Connection.objects.get(workspace=job.workspace, kind="model")
    usage = ModelUsage.objects.create(
        run=run,
        connection=connection,
        provider="anthropic",
        model=connection.default_model,
        status_code=200,
        input_tokens=1_000,
        output_tokens=100,
        cost_usd=None if cost is None else Decimal(cost),
    )
    ModelUsage.objects.filter(pk=usage.pk).update(created_at=at)
    return run


def only_job(report: Any) -> JobForecast:
    [repository] = report.repositories
    [forecast] = repository.jobs
    return forecast


@pytest.mark.django_db
def test_a_daily_job_forecasts_the_month_from_its_recent_runs(job: Job) -> None:
    for day, cost in ((2, "0.40"), (3, "0.50"), (4, "0.90")):
        add_run(job, datetime(2026, 12, day, 9, tzinfo=UTC), cost)
    # Last month's run is in the estimate, not in this month's spend.
    add_run(job, datetime(2026, 11, 30, 9, tzinfo=UTC), "0.60")

    report = spend_report(job.workspace, NOW)
    forecast = only_job(report)

    assert report.month_start == datetime(2026, 12, 1, tzinfo=UTC)
    assert report.spend_usd == Decimal("1.80")
    assert forecast.basis == ForecastBasis.RECENT
    # The middle of 0.40, 0.50, 0.60 and 0.90.
    assert forecast.typical_usd == Decimal("0.55")
    assert forecast.scheduled_runs == 30
    assert forecast.monthly_usd == Decimal("16.50")
    # 9:00 on the 11th to the 31st: 21 more runs.
    assert forecast.rest_of_month_usd == Decimal("0.55") * 21
    assert report.forecast_usd == Decimal("1.80") + Decimal("0.55") * 21
    # The job's month adds up to the report's, and never falls below its spend.
    assert forecast.forecast_usd == report.forecast_usd
    assert report.repositories[0].forecast_usd == report.forecast_usd


@pytest.mark.django_db
def test_runs_started_by_hand_or_webhook_keep_their_recent_pace(job: Job) -> None:
    job.cron = ""
    job.save()
    for day in (12, 20, 28):
        add_run(job, datetime(2026, 11, day, tzinfo=UTC), "1.00", RunStart.WEBHOOK)
    add_run(job, datetime(2026, 12, 5, tzinfo=UTC), "1.00", RunStart.MANUAL)
    # Older than 30 days, so it no longer sets the pace.
    add_run(job, datetime(2026, 11, 1, tzinfo=UTC), "1.00", RunStart.WEBHOOK)

    forecast = only_job(spend_report(job.workspace, NOW))

    assert (forecast.scheduled_runs, forecast.triggered_runs) == (0, 4)
    assert forecast.monthly_usd == Decimal("4.00")
    assert float(forecast.rest_of_month_usd or 0) == pytest.approx(4 * 21.5 / 30)


@pytest.mark.django_db
def test_a_job_without_priced_runs_is_shown_at_its_spend_limit(job: Job) -> None:
    report = spend_report(job.workspace, NOW)
    forecast = only_job(report)

    assert forecast.basis == ForecastBasis.LIMIT
    # $2.00 a run, 30 runs.
    assert forecast.monthly_usd == Decimal("60.00")
    assert report.at_limits_jobs == 1
    assert report.at_limits_usd == Decimal("2.00") * 21
    # The worst case is not a forecast.
    assert report.forecast_usd == 0
    assert forecast.forecast_usd == 0
    assert report.repositories[0].forecast_usd == 0


@pytest.mark.django_db
def test_a_paused_job_forecasts_what_it_already_spent(job: Job) -> None:
    add_run(job, datetime(2026, 12, 2, tzinfo=UTC), "0.70")
    job.enabled = False
    job.save()

    forecast = only_job(spend_report(job.workspace, NOW))

    assert forecast.basis == ForecastBasis.NONE
    assert forecast.forecast_usd == forecast.spend_usd == Decimal("0.70")


@pytest.mark.django_db
def test_paused_jobs_and_unpriced_runs(job: Job) -> None:
    add_run(job, datetime(2026, 12, 2, tzinfo=UTC), cost=None)
    add_run(job, datetime(2026, 12, 3, tzinfo=UTC), cost=None, status="failed")
    job.enabled = False
    job.save()

    report = spend_report(job.workspace, NOW)
    forecast = only_job(report)

    assert forecast.basis == ForecastBasis.NONE
    assert (forecast.paused, forecast.removed) == (True, False)
    assert forecast.monthly_usd is None
    assert report.unpriced_runs == forecast.unpriced_runs == 2


@pytest.mark.django_db
def test_a_subscription_workspace_counts_runs_not_dollars(
    job: Job, settings: Any
) -> None:
    settings.AGENT_IMAGE = "secondshift-agent:test"
    offer_agents()
    login = AgentConnection.objects.create(
        workspace=job.workspace,
        owner=workspace_owner(job.workspace),
        backend="claude_code",
        display_name="Team plan",
        auth_data="never-in-the-response",
    )
    choose_execution(job.workspace, login=login)
    run = make_run(
        job,
        commit_sha="abc",
        scheduled_for=NOW,
        status=Run.Status.SUCCEEDED,
        execution_plan=build_execution_plan(job).stored(),
    )
    Run.objects.filter(pk=run.pk).update(created_at=datetime(2026, 12, 2, tzinfo=UTC))

    report = spend_report(job.workspace, NOW)

    assert report.subscription_runs == 1
    assert only_job(report).basis == ForecastBasis.SUBSCRIPTION
    assert report.forecast_usd == 0


@pytest.mark.django_db
def test_spend_by_model(job: Job) -> None:
    add_run(job, datetime(2026, 12, 2, tzinfo=UTC), "0.30")
    add_run(job, datetime(2026, 12, 3, tzinfo=UTC), "0.20")

    [model] = spend_report(job.workspace, NOW).models

    assert (model.connection, model.model) == ("Anthropic", "claude-opus-5-5")
    assert (model.spend_usd, model.runs, model.requests) == (Decimal("0.50"), 2, 2)


@pytest.mark.django_db
def test_the_report_queries_do_not_grow_with_jobs(
    job: Job, django_assert_max_num_queries: Any
) -> None:
    add_run(job, datetime(2026, 12, 2, tzinfo=UTC))
    for index in range(5):
        other = Job.objects.get(pk=job.pk)
        other.pk = None
        other.key = f"copy-{index}"
        other.save()
        add_run(other, datetime(2026, 12, 3, tzinfo=UTC))

    with django_assert_max_num_queries(12):
        report = spend_report(job.workspace, NOW)

    assert len(report.repositories[0].jobs) == 6


def test_an_every_minute_schedule_is_counted_quickly() -> None:
    job = Job(cron="* * * * *", timezone="UTC")

    count = occurrences(job, NOW, NOW + timedelta(days=30))

    assert count == pytest.approx(30 * 24 * 60, rel=0.001)


@pytest.mark.django_db
def test_members_see_the_spend_report(client: Client, job: Job) -> None:
    add_run(job, datetime.now(UTC) - timedelta(minutes=5), "0.25")
    client.force_login(workspace_owner(job.workspace))

    body = client.get("/api/spend").json()

    assert body["spend_usd"] == 0.25
    assert body["repositories"][0]["jobs"][0]["job"] == "Review"
    assert body["models"][0]["spend_usd"] == 0.25


def copy_job(job: Job, key: str) -> Job:
    other = Job.objects.get(pk=job.pk)
    other.pk = None
    other.key = key
    other.save()
    return other


@pytest.mark.django_db
def test_the_report_covers_one_job_or_one_repository(job: Job) -> None:
    other = copy_job(job, "other")
    add_run(job, datetime(2026, 12, 2, tzinfo=UTC), "0.30")
    add_run(other, datetime(2026, 12, 3, tzinfo=UTC), "0.70")

    one_job = spend_report(job.workspace, NOW, SpendScope(job_id=job.pk))
    repository = spend_report(
        job.workspace, NOW, SpendScope(repository_id=job.repository_id)
    )

    assert only_job(one_job).job_id == job.pk
    assert one_job.spend_usd == Decimal("0.30")
    assert one_job.models[0].spend_usd == Decimal("0.30")
    assert repository.spend_usd == Decimal("1.00")
    assert len(repository.repositories[0].jobs) == 2


@pytest.mark.django_db
def test_the_spend_api_takes_a_job_or_repository_in_the_workspace(
    client: Client, job: Job
) -> None:
    add_run(job, datetime.now(UTC) - timedelta(minutes=5), "0.25")
    client.force_login(workspace_owner(job.workspace))

    by_job = client.get("/api/spend", {"job_id": job.pk}).json()
    by_repository = client.get("/api/spend", {"repository_id": job.repository_id})

    assert by_job["repositories"][0]["jobs"][0]["job_id"] == job.pk
    assert by_repository.json()["spend_usd"] == 0.25
    assert client.get("/api/spend", {"job_id": job.pk + 1000}).status_code == 404
    missing = {"repository_id": job.repository_id + 1000}
    assert client.get("/api/spend", missing).status_code == 404


@pytest.mark.django_db
def test_a_changed_schedule_is_priced_against_the_one_before(job: Job) -> None:
    for day in (2, 3, 4):
        add_run(job, datetime(2026, 12, day, tzinfo=UTC), "0.50")
    job.previous_cron = "0 9 * * 1"
    job.previous_timezone = "UTC"
    job.schedule_changed_at = NOW - timedelta(days=1)
    job.save()

    forecast = only_job(spend_report(job.workspace, NOW))

    # Daily now, weekly before: 30 runs against 4 or 5.
    assert forecast.monthly_usd == Decimal("15.00")
    assert forecast.previous_monthly_usd in (Decimal("2.00"), Decimal("2.50"))
    assert forecast.previous_cron == "0 9 * * 1"

    job.schedule_changed_at = NOW - timedelta(days=15)
    job.save()
    # After two weeks the change is old news.
    assert only_job(spend_report(job.workspace, NOW)).schedule_changed_at is None


@pytest.mark.django_db
def test_the_report_has_spend_per_day_since_last_month(job: Job) -> None:
    add_run(job, datetime(2026, 11, 3, 9, tzinfo=UTC), "0.60")
    add_run(job, datetime(2026, 12, 2, 9, tzinfo=UTC), "0.40")
    add_run(job, datetime(2026, 12, 2, 15, tzinfo=UTC), "0.50")
    # Before last month, so not in the days.
    add_run(job, datetime(2026, 10, 31, 9, tzinfo=UTC), "9.00")

    report = spend_report(job.workspace, NOW)

    assert report.previous_month_start == datetime(2026, 11, 1, tzinfo=UTC)
    # 1 November to 10 December, with no gaps.
    assert len(report.days) == 40
    assert report.days[0].day.isoformat() == "2026-11-01"
    assert report.days[-1].day.isoformat() == "2026-12-10"
    spent = {day.day.isoformat(): day.spend_usd for day in report.days}
    assert spent["2026-11-03"] == Decimal("0.60")
    assert spent["2026-12-02"] == Decimal("0.90")
    assert spent["2026-12-01"] == 0
    assert sum(spent.values()) == Decimal("1.50")


@pytest.mark.django_db
def test_spend_per_day_follows_the_local_day(job: Job, settings: Any) -> None:
    settings.TIME_ZONE = "Europe/Warsaw"
    # 23:30 UTC on 1 December is 00:30 on 2 December in Warsaw.
    add_run(job, datetime(2026, 12, 1, 23, 30, tzinfo=UTC), "0.40")

    report = spend_report(job.workspace, NOW)

    spent = {day.day.isoformat(): day.spend_usd for day in report.days}
    assert spent["2026-12-01"] == 0
    assert spent["2026-12-02"] == Decimal("0.40")


@pytest.mark.django_db
def test_only_runs_on_a_login_count_as_subscription_runs(job: Job) -> None:
    """Which agent ran does not say who paid."""
    for day, connection_id in ((1, 7), (2, None)):
        make_run(
            job,
            scheduled_for=datetime(2026, 12, day, tzinfo=UTC),
            execution_plan=stored_plan(
                execution={
                    "backend": AgentBackend.CLAUDE_CODE,
                    "connection_id": connection_id,
                }
            ),
        )
    # Plans stored before logins existed have no such key.
    old = stored_plan()
    del old["execution"]["connection_id"]
    make_run(job, scheduled_for=datetime(2026, 12, 3, tzinfo=UTC), execution_plan=old)
    Run.objects.update(created_at=datetime(2026, 12, 2, tzinfo=UTC))

    report = spend_report(job.workspace, NOW)

    assert report.subscription_runs == 1


def use_codex_key(job: Job) -> Connection:
    offer_agents()
    Connection.objects.filter(workspace=job.workspace, kind="model").delete()
    connection = Connection.objects.create(
        workspace=job.workspace,
        provider=Connection.Provider.OPENAI,
        kind=Connection.Kind.MODEL,
        display_name="OpenAI",
        status=Connection.Status.CONNECTED,
        default_model="gpt-5.4",
        agent=AgentBackend.CODEX,
    )
    choose_execution(job.workspace, model=connection)
    return connection


@pytest.mark.django_db
def test_a_codex_key_never_promises_a_most_it_can_spend(job: Job) -> None:
    use_codex_key(job)
    report = spend_report(job.workspace, NOW)
    forecast = only_job(report)
    assert forecast.basis == ForecastBasis.UNCAPPED
    assert forecast.monthly_usd is None
    assert (report.at_limits_jobs, report.at_limits_usd) == (0, 0)

    # Recent runs still give an estimate.
    add_run(job, datetime(2026, 12, 9, 9, tzinfo=UTC), "0.50")
    assert only_job(spend_report(job.workspace, NOW)).basis == ForecastBasis.RECENT
