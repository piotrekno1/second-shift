"""Create runs from job policy, whether started by cron, by hand or by a trigger."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.pulls import read_pull_request
from secondshift.jobs.dao import lock_job, save_catch_up
from secondshift.jobs.execution_plan import ExecutionPlan
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import JOB_REMOVED, Job
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.readiness import execution_problems
from secondshift.repositories.github.access import github_access
from secondshift.runs.artifacts import store_run_payload
from secondshift.runs.comment_delivery import record_pending_comment
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import (
    active_job_runs,
    add_event,
    create_run_record,
    create_task,
    has_scheduled_skip,
    job_run_for_slot,
    latest_active_run,
)
from secondshift.runs.history import previous_run_ids
from secondshift.runs.inputs import RunInput, RunRequest
from secondshift.runs.issue_delivery import record_pending_issues
from secondshift.runs.models import Run, Task
from secondshift.runs.orchestration.dispatch import enqueue_run
from secondshift.runs.publishing import record_pending_pull_request
from secondshift.runs.pull_request import review_request
from secondshift.runs.review_fix_delivery import record_pending_fix_reply
from secondshift.runs.usage_waits import held_logins, job_is_held, waits_for_usage


class RunRefused(Exception):
    pass


class RunInProgress(RunRefused):
    """The job already has a run that has not finished."""

    def __init__(
        self, run: Run, message: str = "This job already has a queued or running run."
    ) -> None:
        super().__init__(message)
        self.run = run


def create_attempt(
    task: Task,
    plan: ExecutionPlan,
    inputs: RunInput,
    *,
    started_by: RunStart,
    commit_sha: str,
    scheduled_for: datetime,
    job: Job | None = None,
    workflow_id: str = "",
) -> Run:
    """One run of the task, with the deliveries its plan promises shown as pending."""
    run = create_run_record(
        job=job,
        task=task,
        started_by=started_by,
        commit_sha=commit_sha,
        input_snapshot=inputs.stored(),
        execution_plan=plan.stored(),
        scheduled_for=scheduled_for,
        dbos_workflow_id=workflow_id,
    )
    record_pending_pull_request(run)
    record_pending_issues(run)
    record_pending_fix_reply(run)
    return run


@transaction.atomic
def create_run(
    job: Job,
    scheduled_for: datetime,
    *,
    started_by: RunStart = RunStart.SCHEDULE,
    execution_plan: ExecutionPlan | None = None,
    submitted_by: User | None = None,
    workflow_id: str = "",
) -> Run:
    """Create an assignment and its first attempt in the same transaction."""
    return create_attempt(
        create_task(repository=job.repository, submitted_by=submitted_by),
        build_execution_plan(job) if execution_plan is None else execution_plan,
        RunInput(history_run_ids=tuple(previous_run_ids(job))),
        job=job,
        started_by=started_by,
        commit_sha=job.repository.config_sha,
        scheduled_for=scheduled_for,
        workflow_id=workflow_id,
    )


class RunNotReady(RunRefused):
    """A required approval, connection or model is missing."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(" ".join(problems) or "This job is not ready to run.")
        self.problems = problems


def blocking_run(
    job: Job, request: RunRequest | None, started_by: RunStart
) -> Run | None:
    """The unfinished run that keeps this one from starting, or None.

    Trigger requests about different things may run side by side, up to the
    job's max_parallel_runs. So may pull requests someone asked to review. Any
    other start needs the job to be idle. Runs that wait for their login's usage
    are not in the way of Run now, which may show that usage is back.
    """
    active = active_job_runs(job)
    if active and started_by == RunStart.MANUAL:
        held = held_logins()
        active = [run for run in active if not waits_for_usage(run, held)]
    if request is not None and len(active) < job.max_parallel_runs:
        active = [run for run in active if run.inputs.subject == request.subject]
    return active[0] if active else None


def admit_run(
    job: Job,
    started_by: RunStart,
    request: RunRequest | None = None,
    *,
    submitted_by: User | None = None,
    admit: Callable[[], None] | None = None,
) -> Run:
    """Create a run to start now. The caller hands it to the execution queue.

    Refuses while blocking_run finds one in the way. That limit also stops a
    client stuck in a loop from queuing runs faster than they finish. A trigger
    passes the request it received, and the run keeps it with its input. admit
    runs under the job's lock, after the active-run check, and raises
    RunRefused to stop the start. Checks that count earlier runs belong there,
    so a run that started and finished while this request waited for the lock
    still counts.
    """
    # Starting now does not need the schedule. It still needs the repository.
    if job.removed_at is not None:
        raise RunRefused(JOB_REMOVED)
    if not job.repository.accepts_runs:
        raise RunRefused("Enable the repository before running its jobs.")
    with transaction.atomic():
        # Starts at the same moment wait here, so they never pass the limit.
        lock_job(job)
        if blocking := blocking_run(job, request, started_by):
            raise RunInProgress(blocking)
        if admit is not None:
            admit()
        execution_plan = build_execution_plan(job)
        if not execution_plan.ready:
            raise RunNotReady(execution_problems(job.repository, execution_plan))
        if request is not None and not request.comment:
            execution_plan = execution_plan.model_copy(
                update={"comment_on_pull_request": False, "comments_on_lines": False}
            )
        run = create_run(
            job,
            timezone.now(),
            started_by=started_by,
            execution_plan=execution_plan,
            submitted_by=submitted_by,
        )
        if request is not None:
            inputs = run.inputs.model_copy(
                update={
                    "payload": store_run_payload(run, request.body),
                    "repeat_key": request.repeat_key,
                    "subject": request.subject,
                    "occurred_at": request.occurred_at,
                }
            )
            run.input_snapshot = inputs.stored()
            run.save(update_fields=["input_snapshot"])
            del run.inputs
            record_pending_comment(run)
    return run


def start_run(
    job: Job,
    started_by: RunStart,
    request: RunRequest | None = None,
    *,
    submitted_by: User | None = None,
    admit: Callable[[], None] | None = None,
) -> Run:
    """Start a job now, for someone waiting for the answer. See admit_run.

    A run the queue does not take is marked failed, so they can try again.
    """
    run = admit_run(job, started_by, request, submitted_by=submitted_by, admit=admit)
    enqueue_run(run)
    return run


def create_scheduled_run(
    job: Job, scheduled_for: datetime, *, workflow_id: str = ""
) -> Run | None:
    """Create the run for one cron tick, or skip it while another run is active.

    While the job's login has no usage left, the tick only marks the job for a
    catch-up run. Replay returns the run or honors the skip recorded for the tick.
    """
    with transaction.atomic():
        lock_job(job)
        existing = job_run_for_slot(job, scheduled_for)
        if existing is not None:
            return existing
        slot = scheduled_for.astimezone(UTC).isoformat()
        if has_scheduled_skip(job, slot):
            return None
        if job_is_held(job):
            save_catch_up(job, scheduled_for)
            return None
        active = latest_active_run(job)
        if active is not None:
            add_event(
                active.pk,
                f"Skipped the scheduled run at {scheduled_for:%Y-%m-%d %H:%M %Z} "
                "because this run had not finished.",
                metadata={"skipped_scheduled_for": slot},
            )
            return None
        if job.catch_up_for is not None:
            # This run comes before the worker's catch-up run, and covers it.
            save_catch_up(job, None)
        return create_run(job, scheduled_for, workflow_id=workflow_id)


def requested_review(job: Job, number: int, comment: bool) -> RunRequest:
    """The review someone asked for by number, under the rules events follow."""
    if TriggerKind.GITHUB_PULL_REQUEST not in job.triggers:
        raise RunRefused("This job does not review pull requests.")
    repository = job.repository
    if not repository.is_github:
        raise RunRefused("Local repositories have no pull requests.")
    try:
        access = github_access(repository, credentials.PULL_REQUESTS_READ)
        pull_request = read_pull_request(access.token, access.full_name, number)
    except GitHubError as error:
        raise RunRefused(str(error)) from error
    if pull_request.state != "open":
        raise RunRefused(f"Pull request #{number} is not open.")
    if pull_request.head_repository != pull_request.base_repository:
        raise RunRefused("Pull requests from forks are not reviewed.")
    if pull_request.branch != repository.default_branch:
        raise RunRefused(
            f"Pull request #{number} targets {pull_request.branch}. "
            f"This job reviews pull requests into {repository.default_branch}."
        )
    request = replace(review_request(number, pull_request), comment=comment)
    if job.comment_on_pull_request and not comment:
        # The pull request still needs a posted review of this commit.
        return replace(request, repeat_key=None)
    return request


def start_manual_run(
    job: Job,
    *,
    submitted_by: User | None = None,
    started_by: RunStart = RunStart.MANUAL,
    pull_request: int | None = None,
    comment: bool = False,
) -> Run:
    """Run now, from the dashboard or an MCP client.

    With a pull request number, the run reviews it at its latest commit and
    posts the job's comment only when asked to.
    """
    if pull_request is not None:
        request = requested_review(job, pull_request, comment)
    elif TriggerKind.GITHUB_PULL_REQUEST in job.triggers and not job.cron:
        raise RunRefused("This job reviews pull requests. Give it the number of one.")
    else:
        request = None
    return start_run(job, started_by, request, submitted_by=submitted_by)
