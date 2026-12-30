"""Show each review as a commit status, next to the pull request's checks.

One worker thread compares what the queue and the runs say with what it last
posted, and posts the difference. Nothing else posts, so two updates never race.
A status that was lost is posted again on a later pass.
"""

import logging
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone

from secondshift.connections.github import shows_attribution
from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.statuses import (
    CommitState,
    CommitStatus,
    StatusRefused,
    post_status,
)
from secondshift.jobs.models import Job
from secondshift.repositories.github.access import github_access
from secondshift.repositories.models import Repository
from secondshift.runs.dao import recent_comment_deliveries, review_deliveries
from secondshift.runs.links import run_url
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.pull_request import reviewed_commit
from secondshift.runs.usage_waits import job_is_held, waits_for_usage
from secondshift.triggers.dao import (
    delete_review_statuses,
    forget_settled_statuses,
    review_status,
    unsettled_statuses,
    waiting_reviews,
)
from secondshift.triggers.models import JobTrigger, ReviewStatus
from secondshift.triggers.services import HourlyLimitReached, check_hourly_limit
from secondshift.workspaces.links import reachable_from_github, workspace_url

logger = logging.getLogger(__name__)

# How far back to look for reviews that ended. A pass comes every few seconds.
RECENT = timedelta(hours=1)
# How long a settled status is remembered. Longer than RECENT, so none is
# posted twice.
KEPT = timedelta(days=1)
RETRY_AFTER = timedelta(minutes=10)
# Two days of retries, for example while the App lacks the permission.
MAX_FAILURES = 288

WAITING_FOR_USAGE = "Waiting for usage"
WAITING_FOR_LIMIT = "Waiting: hourly limit reached"
WAITING_FOR_JOB = "Waiting for the job to be free"
WAITING_TO_START = "Waiting to start"
REVIEWING = "Reviewing"
POSTING = "Posting the review"
POSTED = "Review posted"
NOT_FINISHED = "Review did not finish"
NOT_POSTED = "Review was not posted"
NOT_REVIEWED = "Not reviewed"


def may_post(job: Job) -> bool:
    """Only where the job's reviews may be posted too."""
    repository = job.repository
    return (
        repository.is_github
        and repository.allow_github_writes
        and repository.removed_at is None
    )


def status_context(job: Job) -> str:
    """The name GitHub shows. It says SecondShift only where comments do.

    It has the job's key, because two jobs may have the same name.
    """
    if shows_attribution(job.repository.github_connection):
        return f"SecondShift / {job.key}"
    # Never the bare key, which could be the name of a CI status.
    return f"Review / {job.key}"


def details_url(job: Job, run: Run | None) -> str:
    """The run's page, or the job's while no run has started."""
    if not reachable_from_github() or not shows_attribution(
        job.repository.github_connection
    ):
        return ""
    if run is not None:
        return run_url(run)
    return workspace_url(job.repository.workspace.slug, f"/jobs/{job.pk}")


def waiting_status(trigger: JobTrigger) -> CommitStatus:
    job = trigger.job
    description = WAITING_FOR_JOB
    if job_is_held(job):
        description = WAITING_FOR_USAGE
    else:
        try:
            check_hourly_limit(trigger)
        except HourlyLimitReached:
            description = WAITING_FOR_LIMIT
    return CommitStatus(CommitState.PENDING, description, details_url(job, None))


def active_status(job: Job, run: Run) -> CommitStatus:
    description = REVIEWING
    if run.status == Run.Status.QUEUED:
        description = WAITING_FOR_USAGE if waits_for_usage(run) else WAITING_TO_START
    return CommitStatus(CommitState.PENDING, description, details_url(job, run))


def finished_status(job: Job, delivery: RunDelivery) -> CommitStatus:
    state, description = CommitState.ERROR, NOT_POSTED
    if delivery.status == RunDelivery.Status.DELIVERED:
        state, description = CommitState.SUCCESS, POSTED
    elif delivery.run.status != Run.Status.SUCCEEDED:
        description = NOT_FINISHED
    elif delivery.status in (
        RunDelivery.Status.PENDING,
        RunDelivery.Status.RETRYING,
    ):
        state, description = CommitState.PENDING, POSTING
    return CommitStatus(state, description, details_url(job, delivery.run))


def wanted_status(
    job: Job, commit_sha: str, waiting: JobTrigger | None
) -> CommitStatus:
    """What the commit's status should say now.

    A review in progress comes first, then one that waits, then one still being
    posted, then one that was posted, then whatever became of the newest try.
    """
    deliveries = review_deliveries(job, commit_sha)
    for delivery in deliveries:
        if delivery.run.status in Run.ACTIVE_STATUSES:
            return active_status(job, delivery.run)
    if waiting is not None:
        return waiting_status(waiting)
    finished = [finished_status(job, delivery) for delivery in deliveries]
    for state in (CommitState.PENDING, CommitState.SUCCESS, CommitState.ERROR):
        for status in finished:
            if status.state == state:
                return status
    # It left the queue without a run, such as when the pull request closed.
    return CommitStatus(CommitState.ERROR, NOT_REVIEWED, details_url(job, None))


def changed_statuses() -> list[tuple[ReviewStatus, CommitStatus]]:
    """The statuses GitHub doesn't show yet, with what each should say."""
    now = timezone.now()
    # The queue is read before the runs. A request that starts in between is
    # then seen in one of them, never in neither.
    waiting = {
        (event.trigger.job_id, reviewed_commit(event.repeat_key)): event.trigger
        for event in waiting_reviews()
    }
    jobs: dict[tuple[int, str], Job] = {
        key: trigger.job for key, trigger in waiting.items()
    }
    for status in unsettled_statuses():
        jobs.setdefault((status.job_id, status.commit_sha), status.job)
    for delivery in recent_comment_deliveries(now - RECENT):
        run = delivery.run
        if run.job is not None and run.inputs.repeat_key:
            commit_sha = reviewed_commit(run.inputs.repeat_key)
            jobs.setdefault((run.job.pk, commit_sha), run.job)

    changed = []
    for key, job in jobs.items():
        _, commit_sha = key
        if not may_post(job):
            delete_review_statuses(job, commit_sha)
            continue
        status = review_status(job, commit_sha, status_context(job))
        if status.retry_at is not None and status.retry_at > now:
            continue
        wanted = wanted_status(job, commit_sha, waiting.get(key))
        if status.posted != wanted:
            changed.append((status, wanted))
    return changed


def note_failure(status: ReviewStatus) -> None:
    status.failures += 1
    if status.failures >= MAX_FAILURES:
        delete_review_statuses(status.job, status.commit_sha)
        return
    status.retry_at = timezone.now() + RETRY_AFTER
    # GitHub may have taken it and only the reply was lost, so what it shows is
    # unknown. The next try posts whatever the status should say then.
    status.state = ""
    status.save(update_fields=["state", "failures", "retry_at", "updated_at"])


def note_posted(status: ReviewStatus, posted: CommitStatus) -> None:
    status.state = posted.state
    status.description = posted.description
    status.url = posted.url
    status.failures = 0
    status.retry_at = None
    status.save()


def post_statuses(
    repository: Repository, changed: list[tuple[ReviewStatus, CommitStatus]]
) -> int:
    """Post one repository's statuses with one token. Returns how many it posted."""
    posted = 0
    for position, (status, wanted) in enumerate(changed):
        try:
            if position == 0:
                access = github_access(repository, credentials.STATUSES_WRITE)
            post_status(
                access.token,
                access.full_name,
                status.commit_sha,
                status.context,
                wanted,
            )
        except StatusRefused as error:
            logger.warning(
                "GitHub refused a review status in %s: %s", repository.full_name, error
            )
            note_failure(status)
            continue
        except GitHubError as error:
            # Any other error stops them all, such as a missing permission.
            logger.warning(
                "could not post review statuses to %s: %s", repository.full_name, error
            )
            for left, _ in changed[position:]:
                note_failure(left)
            return posted
        note_posted(status, wanted)
        posted += 1
    return posted


def post_review_statuses() -> int:
    """Bring every review's status on GitHub up to date. Returns how many changed."""
    by_repository = defaultdict(list)
    for status, wanted in changed_statuses():
        by_repository[status.job.repository].append((status, wanted))
    posted = sum(post_statuses(*item) for item in by_repository.items())
    forget_settled_statuses(timezone.now() - KEPT)
    return posted
