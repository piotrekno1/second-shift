"""Find pull requests by asking GitHub, where its webhooks cannot reach this server.

A repository added with a token gets no App events, and an App on localhost has
no webhook. The worker lists the open pull requests instead and starts the same
reviews, under the same rules, as an event would.
"""

import logging
from collections import defaultdict

from secondshift.connections.github import can_check
from secondshift.connections.github_app import github_app
from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.pulls import open_pull_requests
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.jobs.dao import active_pull_request_jobs
from secondshift.jobs.models import Job
from secondshift.repositories.github.access import github_access, uses_token
from secondshift.repositories.models import Repository
from secondshift.triggers.dao import (
    forget_seen_commits,
    pull_request_trigger,
    save_check_error,
    save_seen_commits,
    waiting_request,
)
from secondshift.triggers.github import (
    admission,
    pull_request_request,
    ready_for_review,
    withdraw,
)
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.services import polls_github, record, start

logger = logging.getLogger(__name__)

ALREADY_OPEN = (
    "Pull requests that were already open are reviewed after their next push. "
    "Use Run now to review one sooner."
)


def polled_jobs() -> dict[Repository, list[Job]]:
    """The active pull request jobs that no webhook can start, by repository."""
    grouped: dict[Repository, list[Job]] = defaultdict(list)
    for job in active_pull_request_jobs():
        connection = job.repository.github_connection
        if can_check(connection) and polls_github(connection):
            grouped[job.repository].append(job)
    return grouped


def find_pull_requests() -> int:
    """Start a review of each pull request with a commit not seen before.

    Returns how many runs started. A repository that cannot be read says so on
    its jobs' pages and does not hold back the others.
    """
    started = 0
    polled = {
        repository: [pull_request_trigger(job) for job in jobs]
        for repository, jobs in polled_jobs().items()
    }
    # A paused job starts over, so it does not review all it missed at once.
    forget_seen_commits(
        except_for=[item for group in polled.values() for item in group]
    )
    for repository, triggers in polled.items():
        try:
            found = reviewable(repository)
        except GitHubError as error:
            logger.warning(
                "could not list pull requests of %s: %s", repository.full_name, error
            )
            save_check_error(triggers, f"Could not look for pull requests: {error}")
            continue
        save_check_error(triggers, "")
        started += sum(review_new_commits(trigger, found) for trigger in triggers)
    return started


def reviewable(repository: Repository) -> dict[int, GitHubPullRequest]:
    """The open pull requests that are ready for review, by number."""
    access = github_access(repository, credentials.PULL_REQUESTS_READ)
    listed = open_pull_requests(
        access.token, access.full_name, repository.default_branch
    )
    # A token posts as its owner, so only the App's own work can be told apart.
    app = None if uses_token(repository) else github_app()
    return {
        number: pull_request
        for number, pull_request in listed.items()
        if ready_for_review(pull_request, access.repository_id, app)
    }


def review_new_commits(trigger: JobTrigger, found: dict[int, GitHubPullRequest]) -> int:
    """Start or queue a review of each new commit, and remember what was seen."""
    current = {str(number): item.head_sha for number, item in found.items()}
    seen = trigger.seen_commits
    if seen is None:
        # The first look. What is already open is not reviewed all at once.
        save_seen_commits(trigger, current)
        if current:
            record(trigger, TriggerEvent.Outcome.IGNORED, ALREADY_OPEN)
        return 0
    for number in seen.keys() - current.keys():
        if waiting := waiting_request(trigger, f"pull/{number}"):
            withdraw(waiting, int(number))
    # Forgotten once closed or a draft, so a pull request that comes back is new.
    kept = {number: sha for number, sha in seen.items() if number in current}
    started = 0
    for number, pull_request in found.items():
        if kept.get(str(number)) == pull_request.head_sha:
            continue
        request = pull_request_request(number, pull_request)
        received = start(
            trigger, request, admission(trigger, request, active_pull_request_jobs)
        )
        if received.status == 503:
            # It could not be queued, so the next look tries again.
            continue
        started += received.run is not None
        # Saved after each one. A crash in between finds the run by its commit.
        kept[str(number)] = pull_request.head_sha
        save_seen_commits(trigger, kept)
    if kept != seen:
        save_seen_commits(trigger, kept)
    return started
