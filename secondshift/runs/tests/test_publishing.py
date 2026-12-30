"""Publishing a finished run's changes as a draft pull request."""

import io
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.jobs.models import Job
from secondshift.repositories.models import WRITES_NOT_ALLOWED, Repository
from secondshift.repositories.pull_requests import (
    DraftPullRequest,
    PublishedPullRequest,
    PublishError,
)
from secondshift.runs import deliveries, publishing
from secondshift.runs.artifacts import artifact_storage, store_run_text
from secondshift.runs.constants import RETRY_PULL_REQUEST_WORKFLOW, RunStart
from secondshift.runs.models import Run, RunDelivery, RunEvent, RunHandBack
from secondshift.runs.orchestration import workflows
from secondshift.runs.reporting.notifications import run_report_payload
from secondshift.runs.services import create_run
from secondshift.runs.tests.test_collection import artifact_root  # noqa: F401
from secondshift.runs.tests.test_workflows import execution_run
from secondshift.workspaces.dao import workspace_owner

REPORT = "## What changed\n\nREADME.md now says npm install."


@pytest.fixture
def run(db: object, artifact_root: Path) -> Run:  # noqa: F811
    """A finished run that changed one file and asked for a draft."""
    run = execution_run(db)
    Repository.objects.filter(pk=run.repository.pk).update(allow_github_writes=True)
    run.status = Run.Status.SUCCEEDED
    run.summary = "Fixed the setup steps."
    run.finished_at = datetime(2026, 11, 3, 9, 0, tzinfo=UTC)
    run.execution_plan["pull_request"] = {"base": "main", "run_ci": False}
    path = f"runs/{run.pk}/changes.patch"
    artifact_storage().save(path, io.BytesIO(b"diff --git a b\n"))
    run.outputs = {"changes": {"path": path, "file_count": 1, "files": ["README.md"]}}
    run.output_path = store_run_text(run, REPORT).path
    run.save()
    RunDelivery.objects.create(
        run=run, kind=RunDelivery.Kind.PULL_REQUEST, target="current/project into main"
    )
    return Run.objects.get(pk=run.pk)


class Publisher:
    def __init__(self, *results: PublishedPullRequest | Exception) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, bytes, DraftPullRequest]] = []

    def __call__(
        self, repository: Repository, commit: str, patch: Path, draft: Any
    ) -> PublishedPullRequest:
        self.calls.append((commit, patch.read_bytes(), draft))
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


OPENED = PublishedPullRequest(12, "https://github.com/acme/web/pull/12")


def publisher(
    monkeypatch: pytest.MonkeyPatch, *results: PublishedPullRequest | Exception
) -> Publisher:
    fake = Publisher(*results)
    monkeypatch.setattr(publishing, "publish_pull_request", fake)
    return fake


def delivery(run: Run) -> RunDelivery:
    return RunDelivery.objects.get(run=run, kind=RunDelivery.Kind.PULL_REQUEST)


@pytest.mark.django_db
def test_the_stored_patch_and_report_become_a_draft(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    [(commit, patch, draft)] = fake.calls
    assert commit == "a" * 40
    assert patch == b"diff --git a b\n"
    assert draft.branch == f"secondshift/run-{run.pk}"
    assert draft.base == "main"
    assert draft.title == "Review"
    assert draft.body.startswith(REPORT)
    assert f"run {run.pk}" in draft.body
    assert "[skip ci]" in draft.message.splitlines()
    assert draft.committed_at == run.finished_at
    published = delivery(run)
    assert published.status == RunDelivery.Status.DELIVERED
    assert published.external_url == OPENED.url
    assert published.message == "Opened draft #12 with changes to 1 file."
    assert RunEvent.objects.filter(run=run, message__startswith="Pull request").exists()
    payload = run_report_payload(run)
    assert payload["pull_request"] == {"url": OPENED.url}
    assert f"<{OPENED.url}|Review the draft pull request>" in payload["text"]


@pytest.mark.django_db
def test_trusted_repositories_run_ci_on_the_draft(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.execution_plan["pull_request"]["run_ci"] = True
    run.save()
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    assert "[skip ci]" not in fake.calls[0][2].message
    assert publishing.CI_WAITS_NOTE not in fake.calls[0][2].body


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"outputs": {"changes": {"file_count": 0}}}, "The agent made no changes."),
        ({"status": Run.Status.FAILED}, "The run did not succeed."),
        ({"outputs": {}}, "The run's changes could not be collected."),
        (
            {"outputs": {"changes": {"file_count": 900, "too_large": True}}},
            "The changes were larger than 20 MiB, so they were not kept.",
        ),
    ],
)
def test_runs_without_publishable_changes_are_skipped(
    run: Run, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any], reason: str
) -> None:
    Run.objects.filter(pk=run.pk).update(**change)
    fake = publisher(monkeypatch)

    workflows.publish_pull_request_step(run.pk)

    assert fake.calls == []
    assert delivery(run).status == RunDelivery.Status.SKIPPED
    assert delivery(run).message == reason


@pytest.mark.django_db
def test_a_run_that_handed_an_issue_back_lists_no_skipped_draft(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    Run.objects.filter(pk=run.pk).update(outputs={"changes": {"file_count": 0}})
    RunHandBack.objects.create(run=run, call_id="call", number=12, comment="Plan")
    fake = publisher(monkeypatch)

    workflows.publish_pull_request_step(run.pk)

    assert fake.calls == []
    # The hand-back delivery says what happened instead.
    assert not RunDelivery.objects.filter(
        run=run, kind=RunDelivery.Kind.PULL_REQUEST
    ).exists()


@pytest.mark.django_db
def test_an_owner_turning_writes_off_stops_publishing(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    Repository.objects.filter(pk=run.repository.pk).update(allow_github_writes=False)
    fake = publisher(monkeypatch)

    workflows.publish_pull_request_step(run.pk)

    assert fake.calls == []
    assert delivery(run).message == WRITES_NOT_ALLOWED


@pytest.mark.django_db
def test_local_repositories_never_publish(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    Repository.objects.filter(pk=run.repository.pk).update(
        source_type=Repository.SourceType.LOCAL
    )
    fake = publisher(monkeypatch)

    workflows.publish_pull_request_step(run.pk)

    assert fake.calls == []
    assert delivery(run).message == "Local repositories cannot open pull requests."
    text = run_report_payload(Run.objects.get(pk=run.pk))["text"]
    assert "No draft pull request. Local repositories cannot open" in text


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock()
    client.enqueue.side_effect = lambda options, *args: Mock(
        get_workflow_id=lambda: options["workflow_id"]
    )
    monkeypatch.setattr(deliveries, "new_dbos_client", lambda: client)
    return client


@pytest.mark.django_db
def test_a_failed_publish_is_retried_without_the_agent(
    run: Run, monkeypatch: pytest.MonkeyPatch, queue: Mock
) -> None:
    fake = publisher(monkeypatch, PublishError("GitHub refused the push."), OPENED)

    workflows.publish_pull_request_step(run.pk)
    failed = delivery(run)
    assert failed.status == RunDelivery.Status.FAILED
    assert failed.message == "GitHub refused the push."
    assert deliveries.retryable(failed)

    deliveries.retry_delivery(run, failed.pk)
    options, *args = queue.enqueue.call_args.args
    assert options["workflow_name"] == RETRY_PULL_REQUEST_WORKFLOW
    assert args == [run.pk]
    assert delivery(run).status == RunDelivery.Status.RETRYING
    # What the retry workflow runs.
    workflows.publish_pull_request_step(run.pk)

    assert delivery(run).status == RunDelivery.Status.DELIVERED
    assert delivery(run).attempts == 2
    # Both attempts build the same draft, so the same commit is pushed.
    assert fake.calls[0][2] == fake.calls[1][2]

    workflows.publish_pull_request_step(run.pk)
    assert len(fake.calls) == 2


@pytest.mark.django_db
def test_unexpected_errors_fail_the_delivery_without_details(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    publisher(monkeypatch, RuntimeError("token ghs_secret leaked in a trace"))

    workflows.publish_pull_request_step(run.pk)

    assert delivery(run).status == RunDelivery.Status.FAILED
    assert delivery(run).message == "Publishing failed unexpectedly."


@pytest.mark.django_db
def test_runs_publish_before_they_notify(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(
        workflows, "publish_pull_request_step", lambda run_id: order.append("publish")
    )
    monkeypatch.setattr(workflows, "notify", lambda run_id: order.append("notify"))

    workflows.deliver(run.pk)

    assert order == ["publish", "notify"]


@pytest.mark.django_db
def test_each_run_of_a_drafting_job_waits_to_publish(db: object) -> None:
    job = execution_run(db).job
    Job.objects.filter(pk=job.pk).update(open_pull_request=True)
    job.refresh_from_db()

    run = create_run(job, timezone.now(), started_by=RunStart.MANUAL)

    assert run.execution_plan["pull_request"]["base"] == "main"
    assert delivery(run).status == RunDelivery.Status.PENDING
    assert delivery(run).target == "current/project into main"


@pytest.mark.django_db
def test_other_job_runs_have_no_pull_request(db: object) -> None:
    job = execution_run(db).job

    run = create_run(job, timezone.now(), started_by=RunStart.MANUAL)

    assert run.execution_plan["pull_request"] is None
    assert not run.deliveries.exists()


@pytest.mark.django_db
def test_the_job_page_says_whether_its_drafts_can_open(client: Any, db: object) -> None:
    job = execution_run(db).job
    Job.objects.filter(pk=job.pk).update(open_pull_request=True)
    client.force_login(workspace_owner(job.workspace))

    blocked = client.get(f"/api/jobs/{job.pk}").json()
    Repository.objects.filter(pk=job.repository_id).update(allow_github_writes=True)
    allowed = client.get(f"/api/jobs/{job.pk}").json()

    assert (blocked["open_pull_request"], blocked["github_writes_allowed"]) == (
        True,
        False,
    )
    assert blocked["on_github"] is True
    assert allowed["github_writes_allowed"] is True
    Repository.objects.filter(pk=job.repository_id).update(
        source_type=Repository.SourceType.LOCAL
    )
    local = client.get(f"/api/jobs/{job.pk}").json()
    assert (local["on_github"], local["github_writes_allowed"]) == (
        False,
        False,
    )


def github_source(run: Run, auth: str, attribution: bool | None = None) -> None:
    """Reach the run's repository through an App or a token connection."""
    connection = Connection.objects.create(
        workspace_id=run.repository.workspace_id,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=auth,
        display_name="GitHub · ada",
        external_account_id="token:ada"
        if auth == Connection.AuthStrategy.API_KEY
        else "99",
        attribution=attribution,
    )
    Repository.objects.filter(pk=run.repository.pk).update(github_connection=connection)


@pytest.mark.django_db
def test_an_app_draft_names_secondshift(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    github_source(run, Connection.AuthStrategy.MANAGED)
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    draft = fake.calls[0][2]
    assert draft.branch == f"secondshift/run-{run.pk}"
    assert draft.body == (
        f"{REPORT}\n\n{publishing.CI_WAITS_NOTE}\n\n---\n\n"
        f"Opened by SecondShift from run {run.pk} at {'a' * 12}. Job: `Review` "
        f"([skill](https://github.com/current/project/blob/{'a' * 40}/SKILL.md))."
    )
    assert draft.message == (
        f"Review\n\n[skip ci]\n\nSecondShift-Run: {run.pk}\nSecondShift-Job: Review"
        # GitHub lists SecondShift's account among the repository's contributors.
        "\nCo-authored-by: SecondShift"
        " <359045448+secondshift-bot@users.noreply.github.com>"
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("auth", "attribution"),
    [
        (Connection.AuthStrategy.API_KEY, None),
        (Connection.AuthStrategy.MANAGED, False),
    ],
)
def test_without_attribution_nothing_names_secondshift(
    run: Run, monkeypatch: pytest.MonkeyPatch, auth: str, attribution: bool | None
) -> None:
    github_source(run, auth, attribution)
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    draft = fake.calls[0][2]
    # A personal token posts as a person, so by default the draft looks
    # like theirs: a branch named after the title and the report alone.
    assert draft.branch == f"review-{run.pk}"
    # Until CI runs, the description says it hasn't, without naming SecondShift.
    assert draft.body == f"{REPORT}\n\n{publishing.CI_WAITS_NOTE}"
    assert "SecondShift" not in publishing.CI_WAITS_NOTE
    assert draft.message == "Review\n\n[skip ci]"


@pytest.mark.django_db
def test_a_token_owner_can_name_secondshift(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    github_source(run, Connection.AuthStrategy.API_KEY, attribution=True)
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    draft = fake.calls[0][2]
    assert draft.branch == f"secondshift/run-{run.pk}"
    assert f"SecondShift-Run: {run.pk}\nSecondShift-Job: Review\n" in draft.message
    assert draft.message.endswith(f"Co-authored-by: {publishing.CO_AUTHOR}")


@pytest.mark.django_db
def test_a_title_without_letters_still_names_the_branch(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    github_source(run, Connection.AuthStrategy.API_KEY)
    Job.objects.filter(pk=run.job_id).update(name="🚀 !!")
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    assert fake.calls[0][2].branch == f"changes-{run.pk}"


@pytest.mark.django_db
def test_a_report_heading_names_the_draft(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    github_source(run, Connection.AuthStrategy.API_KEY)
    report = "# Reject queued cron ticks\n\nCloses #377\n\n" + REPORT
    run.output_path = store_run_text(run, report).path
    run.save(update_fields=["output_path"])
    fake = publisher(monkeypatch, OPENED)

    workflows.publish_pull_request_step(run.pk)

    draft = fake.calls[0][2]
    assert draft.title == "Reject queued cron ticks"
    assert draft.branch == f"reject-queued-cron-ticks-{run.pk}"
    # The title is not repeated as the description's first line.
    assert draft.body == f"Closes #377\n\n{REPORT}\n\n{publishing.CI_WAITS_NOTE}"
    assert draft.message.startswith("Reject queued cron ticks\n")


@pytest.mark.parametrize(
    ("report", "body"),
    [
        ("# Fix prices\n\nDetails.", "Details."),
        ("# Fix prices", ""),
        ("All done.\n\n---\n\n# Fix prices\n\nDetails.", "All done.\n\nDetails."),
        ("All done.\n# Fix prices\nDetails.", "All done.\n\nDetails."),
        ("Two bugs.\nBoth real.\n\n# Fix prices", "Two bugs.\nBoth real."),
        ("---\n\n# Fix prices\n\nDetails.", "Details."),
    ],
)
def test_a_heading_near_the_start_names_the_draft(report: str, body: str) -> None:
    assert publishing.title_and_report(report, "Job") == ("Fix prices", body)


@pytest.mark.parametrize(
    "report",
    [
        "",
        "Details.",
        "# \n\nDetails.",
        "#377 is fixed.",
        "One.\n\nTwo.\n\n# Findings",
        "## Summary\n\n# Findings",
        "Summary\n\n## Fix\n\n# Findings",
        "```sh\n# Install\nmake\n```",
        "Ran:\n\n```sh\n# Install\nmake\n```",
        "Ran:\n```sh\n\n# Install\nmake\n```",
    ],
)
def test_later_headings_and_code_do_not_name_the_draft(report: str) -> None:
    assert publishing.title_and_report(report, "Job") == ("Job", report.strip())


def test_sandbox_links_become_repository_paths() -> None:
    report = (
        "**Fix.** See [services.py](/workspace/secondshift/runs/services.py:45) "
        "and the [Migration](/workspace/secondshift/runs/migrations/0016_tick.py). "
        "Earlier: [PR #400](https://github.com/acme/app/pull/400)."
    )

    # GitHub can't open sandbox paths. Other links stay.
    assert publishing.repository_paths(report) == (
        "**Fix.** See `secondshift/runs/services.py:45` "
        "and the Migration (`secondshift/runs/migrations/0016_tick.py`). "
        "Earlier: [PR #400](https://github.com/acme/app/pull/400)."
    )
