"""Where a review's line comments may go, and submitting them."""

import json
from pathlib import Path
from typing import Any

import anyio
import pytest

from secondshift.jobs.models import Job
from secondshift.repositories.changes import Change, ChangedFile, ChangeKind, Changes
from secondshift.runs.artifacts import (
    artifact_storage,
    store_conversation,
    store_diff_lines,
)
from secondshift.runs.execution.agent_broker import broker_tools
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.execution.review import (
    LINE_TOOL_NAME,
    TOOL_NAME,
    line_review_tool,
    review_tool,
    submit_line_review,
)
from secondshift.runs.execution.run import run_prompt
from secondshift.runs.inputs import Conversation
from secondshift.runs.line_comments import (
    LineComment,
    Side,
    commented_places,
    diff_lines,
    file_lines,
    submitted_report,
)
from secondshift.runs.models import Run
from secondshift.runs.tests.test_collection import artifact_root  # noqa: F401
from secondshift.runs.tests.test_payload import job  # noqa: F401
from secondshift.runs.tests.test_review_tool import context, review_run

DIFF = b"""diff --git a/a.py b/a.py
index 1..2 100644
--- a/a.py
+++ b/a.py
@@ -1,6 +1,6 @@
 one
-two
--- three
+2
+++ 3
 four
 five
 six
@@ -20 +20,2 @@ def f():
-old
+new
+newer
\\ No newline at end of file
"""


def changes(*files: ChangedFile) -> Changes:
    return Changes("a" * 40, files)


def line_run(job: Job) -> Run:  # noqa: F811
    """A run that comments on the lines of DIFF, and wrote on line 6 before."""
    Job.objects.filter(pk=job.pk).update(comments_on_lines=True)
    run = review_run(job)
    lines = diff_lines(changes(ChangedFile(Change("a.py", ChangeKind.MODIFIED), DIFF)))
    thread = {"path": "a.py", "line": 6, "comments": [{"yours": True}]}
    assert run.inputs.pull_request is not None
    run.input_snapshot = run.inputs.model_copy(
        update={
            "pull_request": run.inputs.pull_request.model_copy(
                update={
                    "diff_lines_path": store_diff_lines(run, json.dumps(lines).encode())
                }
            ),
            "conversation": Conversation(
                path=store_conversation(run, json.dumps({"threads": [thread]}).encode())
            ),
        }
    ).stored()
    run.save(update_fields=["input_snapshot"])
    return Run.objects.get(pk=run.pk)


def comment(line: int, **fields: Any) -> LineComment:
    return LineComment(
        path=fields.pop("path", "a.py"),
        line=line,
        body=fields.pop("body", "Bug"),
        **fields,
    )


def test_the_diff_says_which_lines_can_have_a_comment() -> None:
    # "--- three" and "+++ 3" are changed lines here, not a file header.
    assert file_lines(DIFF) == {
        Side.BEFORE: [(2, 3), (20, 20)],
        Side.AFTER: [(1, 6), (20, 21)],
    }


def test_new_deleted_and_undiffed_files() -> None:
    added = b"diff --git a/n b/n\n--- /dev/null\n+++ b/n\n@@ -0,0 +1,2 @@\n+a\n+b\n"
    deleted = b"diff --git a/d b/d\n--- a/d\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-a\n-b\n"
    lines = diff_lines(
        changes(
            ChangedFile(Change("n", ChangeKind.ADDED), added),
            ChangedFile(Change("d", ChangeKind.DELETED), deleted),
            ChangedFile(Change("big", ChangeKind.ADDED), too_large=True),
            ChangedFile(Change("caf\udce9", ChangeKind.ADDED), added),
        )
    )
    assert lines == {
        "n": {Side.BEFORE: [], Side.AFTER: [(1, 2)]},
        "d": {Side.BEFORE: [(1, 2)], Side.AFTER: []},
    }


def test_only_the_jobs_own_threads_that_still_fit_are_taken() -> None:
    mine = [{"yours": True}, {"author": "ada"}]
    threads = [
        {"path": "a.py", "line": 1, "comments": mine},
        {"path": "a.py", "line": 2, "comments": mine, "before_the_change": True},
        {"path": "a.py", "line": 3, "comments": mine, "outdated": True},
        {"path": "a.py", "line": 4, "comments": [{"author": "ada"}]},
    ]
    assert commented_places(json.dumps({"threads": threads}).encode()) == {
        ("a.py", 1, False),
        ("a.py", 2, True),
    }


def test_a_run_with_line_comments_has_only_that_tool(
    job: Job,  # noqa: F811
    artifact_root: Path,  # noqa: F811
) -> None:
    run = line_run(job)
    deps = context(run)

    assert anyio.run(line_review_tool().prepare_tool_def, deps) is not None
    assert anyio.run(review_tool().prepare_tool_def, deps) is None
    assert LINE_TOOL_NAME in broker_tools(run)
    assert TOOL_NAME not in broker_tools(run)
    assert f"call {LINE_TOOL_NAME}" in run_prompt(run)


def test_a_submitted_review_and_its_comments_are_the_report(
    job: Job,  # noqa: F811
    artifact_root: Path,  # noqa: F811
) -> None:
    run = line_run(job)
    submit_line_review(context(run), "Old", [comment(1)])

    result = submit_line_review(
        context(run),
        " Two bugs. ",
        [comment(21, start_line=20), comment(3, removed=True)],
    )

    assert result["submitted"] is True
    report = "Two bugs.\n\n- `a.py:20-21`: Bug\n- `a.py:3` (removed): Bug"
    assert submitted_report(run) == report
    assert AgentResult.finished(run, "Done.").summary == report


def test_two_problems_on_one_line_are_two_comments(
    job: Job,  # noqa: F811
    artifact_root: Path,  # noqa: F811
) -> None:
    result = submit_line_review(
        context(line_run(job)), "Two bugs.", [comment(5), comment(5, body="Slow")]
    )
    assert result["submitted"] is True


def test_backticks_in_a_replacement_stay_inside_its_block() -> None:
    found = comment(1, replacement="```sh\nls\n```\n")
    assert found.suggestion == "````suggestion\n```sh\nls\n```\n````"
    assert found.plain_text.endswith("Replace it with:\n\n````\n```sh\nls\n```\n````")
    assert comment(1).suggestion == ""


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (comment(1, path="other.py"), "does not show this file"),
        (comment(7), "Its lines there: 1-6, 20-21"),
        (comment(20, start_line=5), "does not show it"),
        (comment(4, removed=True), "Its removed lines there: 2-3, 20-20"),
        (comment(2, start_line=3), "start_line is after line"),
        (comment(6), "already have a comment"),
        (comment(3, removed=True, replacement="x"), "can't have a replacement"),
        (comment(1, body="Bug\n```suggestion\nx\n```"), "in replacement"),
    ],
)
def test_one_misplaced_comment_submits_nothing(
    job: Job,  # noqa: F811
    artifact_root: Path,  # noqa: F811
    bad: LineComment,
    problem: str,
) -> None:
    run = line_run(job)

    result = submit_line_review(context(run), "Bugs.", [comment(5), bad])

    assert result["submitted"] is False
    [found] = result["problems"]
    assert found.startswith(bad.place)
    assert problem in found
    assert submitted_report(run) == ""


def test_the_stored_lines_are_deleted_with_the_run(
    job: Job,  # noqa: F811
    artifact_root: Path,  # noqa: F811
    django_capture_on_commit_callbacks: Any,
) -> None:
    run = line_run(job)
    assert run.inputs.pull_request is not None
    path = run.inputs.pull_request.diff_lines_path
    assert artifact_storage().exists(path)
    with django_capture_on_commit_callbacks(execute=True):
        run.delete()
    assert not artifact_storage().exists(path)
