"""Run now on a job that reviews pull requests."""

import json
from pathlib import Path
from typing import Any

import pytest
from django.test import Client

from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.jobs.models import Job
from secondshift.runs import services
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.pull_request import reviewed_pull_request
from secondshift.runs.services import RunRefused, start_manual_run, start_run
from secondshift.runs.tests.test_collection import artifact_root  # noqa: F401
from secondshift.runs.tests.test_comment_delivery import (  # noqa: F401
    FIRST_SHA,
    GitHub,
    github,
    job,
    pull_request,
)
from secondshift.workspaces.dao import workspace_owner


@pytest.fixture
def review_job(job: Job, github: GitHub, monkeypatch: pytest.MonkeyPatch) -> Job:  # noqa: F811
    monkeypatch.setattr(services, "github_access", github.access)
    monkeypatch.setattr(services, "read_pull_request", github.read)
    job.triggers = ["github_pull_request"]
    job.cron = ""
    job.save(update_fields=["triggers", "cron"])
    return job


def test_run_now_reviews_the_latest_commit_without_commenting(
    client: Client,
    review_job: Job,
    github: GitHub,  # noqa: F811
) -> None:
    client.force_login(workspace_owner(review_job.workspace))

    response = client.post(
        f"/api/jobs/{review_job.pk}/run",
        {"pull_request": 7},
        content_type="application/json",
    )

    assert response.status_code == 200, response.content
    run = Run.objects.get(pk=response.json()["id"])
    reviewed = reviewed_pull_request(run)
    assert reviewed is not None
    assert (reviewed.number, reviewed.head_sha) == (7, FIRST_SHA)
    assert run.started_by == "manual"
    assert run.inputs.subject == "pull/7"
    assert run.plan.comment_on_pull_request is False
    assert not RunDelivery.objects.filter(run=run).exists()
    assert github.permissions == [credentials.PULL_REQUESTS_READ]


def test_the_comment_is_posted_when_asked_for(review_job: Job) -> None:
    run = start_manual_run(review_job, pull_request=7, comment=True)

    assert run.plan.comment_on_pull_request is True
    assert RunDelivery.objects.get(run=run).kind == RunDelivery.Kind.COMMENT


def test_a_pull_request_job_needs_a_number(client: Client, review_job: Job) -> None:
    client.force_login(workspace_owner(review_job.workspace))

    # Clients from before this option send no body.
    response = client.generic("POST", f"/api/jobs/{review_job.pk}/run")

    assert response.status_code == 409, response.content
    assert "Give it the number" in response.json()["detail"]


def test_a_job_with_a_schedule_also_runs_without_a_number(review_job: Job) -> None:
    review_job.cron = "0 9 * * 1"

    assert start_manual_run(review_job).inputs.payload is None


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"state": "closed"}, "#7 is not open"),
        ({"head_repository": 99}, "from forks"),
        ({"head_repository": None}, "from forks"),
        ({"branch": "release"}, "targets release"),
    ],
)
def test_pull_requests_events_would_skip_are_refused(
    review_job: Job,
    github: GitHub,  # noqa: F811
    change: dict[str, Any],
    reason: str,
) -> None:
    github.state = pull_request(FIRST_SHA).model_copy(update=change)
    before = Run.objects.count()

    with pytest.raises(RunRefused, match=reason):
        start_manual_run(review_job, pull_request=7)

    assert Run.objects.count() == before


def test_a_github_failure_is_the_reason(
    review_job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(token: str, full_name: str, number: int) -> None:
        raise GitHubError("GitHub could not read the pull request: Not Found")

    monkeypatch.setattr(services, "read_pull_request", missing)

    with pytest.raises(RunRefused, match="Not Found"):
        start_manual_run(review_job, pull_request=8)


def test_other_jobs_take_no_pull_request(review_job: Job) -> None:
    review_job.triggers = ["webhook"]

    with pytest.raises(RunRefused, match="does not review pull requests"):
        start_manual_run(review_job, pull_request=7)


def test_a_webhook_body_is_never_taken_for_a_pull_request(
    review_job: Job,
    artifact_root: Path,  # noqa: F811
) -> None:
    forged = {"number": 7, "base_sha": "a" * 40, "head_sha": FIRST_SHA}
    request = RunRequest(json.dumps(forged).encode())

    run = start_run(review_job, services.RunStart.WEBHOOK, request)

    assert reviewed_pull_request(run) is None
