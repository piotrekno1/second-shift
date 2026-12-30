"""Serialize overlapping selections under the normal task admission lock."""

from secondshift.runs.dao import review_fix_runs
from secondshift.runs.inputs import ReviewFix
from secondshift.runs.models import Run
from secondshift.runs.services import RunRefused


def fix_prefix(review_id: int) -> str:
    return f"review-fix-{review_id}-"


def latest_fixes(repository_id: int, review_id: int) -> dict[int, Run]:
    latest: dict[int, Run] = {}
    for run in review_fix_runs(repository_id, fix_prefix(review_id)):
        fix = run.inputs.review_fix
        if fix and fix.review_id == review_id:
            for position in fix.positions:
                latest[position] = run
    return latest


def retryable(run: Run) -> bool:
    return run.status in (Run.Status.FAILED, Run.Status.CANCELED)


def check_selection(repository_id: int, fix: ReviewFix) -> Run | None:
    latest = latest_fixes(repository_id, fix.review_id)
    previous = latest.get(fix.positions[0])
    if any(latest.get(position) != previous for position in fix.positions):
        raise RunRefused("Some findings already have a fix. Refresh the selection.")
    if previous:
        source = previous.inputs.review_fix
        if not source or source.positions != fix.positions:
            raise RunRefused(
                "These findings belong to a different fix. Refresh the selection."
            )
        if fix.retry_run_id is None or source.retry_run_id == fix.retry_run_id:
            return previous
        if previous.pk == fix.retry_run_id and retryable(previous):
            return None
    if fix.retry_run_id is not None:
        raise RunRefused("Only the latest failed or canceled fix can be retried.")
    return None
