"""The tool that submits a review for its pull request."""

from datetime import UTC, datetime

import anyio
import pytest
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.models.test import TestModel
from pydantic_ai.usage import RunUsage

from secondshift.jobs.models import Job
from secondshift.runs.artifacts import read_text
from secondshift.runs.constants import RunStart
from secondshift.runs.execution.agent_broker import broker_tools
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.execution.review import (
    TOOL_NAME,
    comments_on_lines,
    review_tool,
    submit_review,
    submits_review,
)
from secondshift.runs.execution.run import run_prompt
from secondshift.runs.execution.workspace_tools import WorkspaceToolDeps
from secondshift.runs.inputs import PullRequestFiles, PullRequestPayload, RunRequest
from secondshift.runs.line_comments import submitted_report
from secondshift.runs.models import Run
from secondshift.runs.services import start_run
from secondshift.runs.tests.test_payload import job  # noqa: F401


def context(run: Run) -> RunContext[WorkspaceToolDeps]:
    deps = WorkspaceToolDeps(
        run_id=run.pk,
        session_id="run-1",
        max_output_chars=100_000,
        deadline=datetime(2100, 1, 1, tzinfo=UTC),
        review=submits_review(run),
        line_comments=comments_on_lines(run),
    )
    return RunContext(deps=deps, model=TestModel(), usage=RunUsage(), tool_call_id="1")


def review_run(job: Job, comment: bool = True) -> Run:  # noqa: F811
    """A run whose sandbox has pull request 7."""
    Job.objects.filter(pk=job.pk).update(comment_on_pull_request=True)
    payload = PullRequestPayload(number=7, base_sha="a" * 40, head_sha="b" * 40)
    run = start_run(
        Job.objects.get(pk=job.pk),
        RunStart.GITHUB_PULL_REQUEST,
        RunRequest(
            payload.model_dump_json().encode(), subject="pull/7", comment=comment
        ),
    )
    files = PullRequestFiles(number=7, head_sha="b" * 40, changed=1)
    run.input_snapshot = run.inputs.model_copy(update={"pull_request": files}).stored()
    run.save(update_fields=["input_snapshot"])
    return Run.objects.get(pk=run.pk)


@pytest.mark.parametrize("comment", [True, False])
def test_only_a_run_that_comments_has_the_tool(job: Job, comment: bool) -> None:  # noqa: F811
    run = review_run(job, comment)

    offered = anyio.run(review_tool().prepare_tool_def, context(run))

    assert (offered is not None) is comment
    assert (TOOL_NAME in broker_tools(run)) is comment
    assert (f"call {TOOL_NAME}" in run_prompt(run)) is comment


def test_the_submitted_review_is_the_runs_report(job: Job) -> None:  # noqa: F811
    run = review_run(job)
    submit_review(context(run), "First try")
    submit_review(context(run), "  - `a.py:3`: rename it.\n")

    result = AgentResult.finished(run, "Wait, let me re-read that.")

    assert submitted_report(run) == "- `a.py:3`: rename it."
    assert result.summary == "- `a.py:3`: rename it."
    assert result.output is not None
    assert read_text(result.output.path, 1000)[0] == "- `a.py:3`: rename it."


def test_an_empty_review_is_refused(job: Job) -> None:  # noqa: F811
    with pytest.raises(ModelRetry):
        submit_review(context(review_run(job)), "  ")
