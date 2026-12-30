"""An authorized person can request one isolated fix for a posted finding."""

# ruff: noqa: F811

from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from django.conf import settings as django_settings
from django.test import Client
from django.utils import timezone
from pydantic import ValidationError

from secondshift.github.conversation import LineComment as GitHubComment
from secondshift.github.errors import GitHubError
from secondshift.jobs.execution_plan import SkillSourcePlan
from secondshift.jobs.manifest import DEFAULT_FIXER, JobManifest
from secondshift.jobs.models import Job
from secondshift.repositories.pull_requests import PublishedPullRequest
from secondshift.runs import publishing, review_fix_delivery, review_fixes, submissions
from secondshift.runs.artifacts import store_run_text
from secondshift.runs.conversation import comment_marker, finding_marker, without_marker
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.execution.run import run_prompt
from secondshift.runs.inputs import ReviewFix
from secondshift.runs.models import Run, RunDelivery, Task
from secondshift.runs.orchestration import dispatch, workflows
from secondshift.runs.review_fix_instructions import DEFAULT_FIX_INSTRUCTIONS
from secondshift.runs.services import RunRefused
from secondshift.runs.submissions import external_source, resubmission
from secondshift.runs.tests.test_collection import artifact_root  # noqa: F401
from secondshift.runs.tests.test_comment_delivery import (
    FIRST_SHA,
    GitHub,
    github,  # noqa: F401
    job,  # noqa: F401
    line_review,
    pull_request,
)
from secondshift.workspaces.dao import workspace_owner
from secondshift.workspaces.models import WorkspaceMembership
from secondshift.workspaces.tests.factories import make_workspace

FIX_SKILL = ".agents/skills/fix-review-finding/SKILL.md"


@pytest.fixture
def review(
    job: Job, github: GitHub, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> Run:
    settings.FRONTEND_URL = "https://secondshift.example"
    Job.objects.filter(pk=job.pk).update(
        comments_on_lines=True, fix_skill_path=FIX_SKILL
    )
    job.refresh_from_db()
    run = line_review(job)
    workflows.comment_step(run.pk)
    monkeypatch.setattr(review_fix_delivery, "github_access", github.access)
    monkeypatch.setattr(review_fix_delivery, "read_pull_request", github.read)
    monkeypatch.setattr(review_fixes, "github_access", github.access)
    monkeypatch.setattr(
        review_fixes, "line_comments", lambda *args: [thread(run, github)]
    )
    monkeypatch.setattr(
        submissions,
        "external_source",
        lambda workspace, definition: SkillSourcePlan(
            repository=definition.skill_source.repository,
            commit_sha=definition.skill_source.ref,
        ),
    )
    monkeypatch.setattr(submissions, "skill_commit", lambda *args: FIRST_SHA)
    monkeypatch.setattr(submissions, "enqueue_run", lambda run: None)
    monkeypatch.setattr(submissions, "queue_fix_update", Mock())
    monkeypatch.setattr(publishing, "published_pull_request", lambda *args: None)
    return run


def thread(run: Run, github: GitHub, **changes: Any) -> GitHubComment:
    data = {
        "id": 42,
        "user": {"login": github.account},
        "body": finding_marker(run, 2) + "\n\nNeeded.",
        "path": "a.py",
        "line": 9,
        "created_at": "2026-12-30T10:00:00Z",
        "updated_at": "2026-12-30T10:00:00Z",
        **changes,
    }
    return GitHubComment.model_validate(data)


def start(review: Run, instructions: str = "") -> Run:
    return review_fixes.start_fix(
        review, 2, instructions, workspace_owner(review.repository.workspace)
    ).run


def test_link_opens_confirmation_and_keeps_native_suggestions(
    review: Run,
    github: GitHub,
) -> None:
    [(_, [suggestion, finding])] = github.reviews
    assert "```suggestion" in suggestion.body
    assert "Fix with SecondShift" not in suggestion.body
    assert finding_marker(review, 2) in finding.body
    assert f"/runs/{review.pk}?fix=2" in finding.body
    assert f"/blob/{review.commit_sha}/" in finding.body
    assert without_marker(finding.body, comment_marker(review)).startswith("Needed.")


def test_preview_spends_nothing_and_submission_pins_source_and_target(
    review: Run, client: Client, django_capture_on_commit_callbacks: Any
) -> None:
    owner = workspace_owner(review.repository.workspace)
    client.force_login(owner)
    before = Task.objects.count()
    url = f"/api/runs/{review.pk}/findings/2"
    preview = client.get(url)
    assert preview.status_code == 200
    assert preview.json()["skill"] == FIX_SKILL
    assert preview.json()["existing_run_id"] is None
    assert Task.objects.count() == before
    with django_capture_on_commit_callbacks(execute=True):
        response = client.post(
            url + "/fix",
            {"instructions": "Add a regression test."},
            content_type="application/json",
        )
    assert response.status_code == 200, response.content
    fix = Run.objects.get(pk=response.json()["run"]["id"])
    assert fix.job_id is None
    assert fix.commit_sha == FIRST_SHA
    assert fix.plan.repository.config_sha == FIRST_SHA
    assert fix.plan.job.skill_source == SkillSourcePlan(
        repository=review.repository.full_name, commit_sha=review.commit_sha
    )
    assert fix.plan.job.skill_path == FIX_SKILL
    assert fix.plan.pull_request.base == "fix"
    assert fix.plan.capabilities == ()
    assert fix.plan.runner.setup == ()
    assert fix.inputs.review_fix == ReviewFix(
        review_id=review.pk,
        number=7,
        head_sha=FIRST_SHA,
        positions=(2,),
        comment_ids=(42,),
        instructions="Add a regression test.",
    )
    assert "Needed." in fix.inputs.submission_input
    assert "Add a regression test." in fix.inputs.submission_input
    assert fix.deliveries.filter(kind="comment").exists()
    assert fix.deliveries.filter(kind="pull_request").exists()
    assert Task.objects.count() == before + 1
    repeat = client.post(
        url + "/fix", {"instructions": "Another click"}, content_type="application/json"
    )
    assert repeat.status_code == 200
    assert repeat.json()["started"] is False
    assert repeat.json()["run"]["id"] == fix.pk
    with pytest.raises(RunRefused, match="new review"):
        resubmission(fix, "again")


def use_default_fixer(review: Run) -> Run:
    """The review as a job with fix_with: default would have left it."""
    Job.objects.filter(pk=review.job_id).update(fix_skill_path=DEFAULT_FIXER)
    review.execution_plan = {**review.execution_plan, "fix_skill_path": DEFAULT_FIXER}
    review.save(update_fields=["execution_plan"])
    return Run.objects.get(pk=review.pk)


def test_the_default_fixer_needs_no_skill(
    review: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    review = use_default_fixer(review)
    monkeypatch.setattr(submissions, "external_source", external_source)
    preview = review_fixes.preview_finding(review, 2)
    assert (preview.skill, preview.skill_url) == ("", "")
    fix = Run.objects.get(pk=start(review, "Keep the API stable.").pk)
    assert fix.plan.job.skill_path == ""
    assert fix.plan.job.skill_source is None
    assert fix.commit_sha == FIRST_SHA
    assert fix.plan.capabilities == ()
    assert fix.plan.pull_request.base == "fix"
    # The run keeps the text it got, apart from the findings and their limit.
    assert fix.inputs.review_fix.default_instructions == DEFAULT_FIX_INSTRUCTIONS
    assert DEFAULT_FIX_INSTRUCTIONS not in fix.inputs.submission_input
    prompt = run_prompt(fix)
    assert prompt.index(DEFAULT_FIX_INSTRUCTIONS) < prompt.index("Needed.")
    assert "Keep the API stable." in prompt


def test_a_fix_runs_the_setup_its_review_had(review: Run) -> None:
    setup = ("npm ci --ignore-scripts", "uv sync")
    runner = {**review.execution_plan["runner"], "setup": list(setup)}
    review.execution_plan = {**review.execution_plan, "runner": runner}
    review.save(update_fields=["execution_plan"])
    # What the job says now doesn't change what an older review offers.
    Job.objects.filter(pk=review.job_id).update(setup=["curl example.com"])
    review = Run.objects.get(pk=review.pk)
    preview = review_fixes.preview_finding(review, 2)
    assert preview.setup == list(setup)
    fix = Run.objects.get(pk=start(review).pk)
    assert fix.plan.runner.setup == setup
    assert fix.commit_sha == FIRST_SHA
    # The task itself still names none, so nobody can submit one with setup.
    assert not fix.inputs.definition["setup"]


def test_a_repository_fixer_replaces_the_default_instructions(review: Run) -> None:
    fix = start(review)
    assert DEFAULT_FIX_INSTRUCTIONS not in run_prompt(fix)
    assert FIX_SKILL.rsplit("/", 1)[1] in run_prompt(fix)


def test_changing_the_fixer_stops_older_reviews_from_starting_fixes(
    review: Run,
) -> None:
    Job.objects.filter(pk=review.job_id).update(fix_skill_path=DEFAULT_FIXER)
    with pytest.raises(RunRefused, match="does not offer fixes"):
        start(Run.objects.get(pk=review.pk))


def test_the_example_skill_starts_as_the_default_instructions() -> None:
    example = Path(django_settings.BASE_DIR, "examples/pull-request-review", FIX_SKILL)
    assert example.read_text().split("---\n", 2)[2].strip() == (
        DEFAULT_FIX_INSTRUCTIONS.strip()
    )


@pytest.mark.parametrize("position", [0, -1, 3, 1])
def test_unknown_findings_and_native_suggestions_cannot_start_tasks(
    review: Run, position: int
) -> None:
    with pytest.raises(RunRefused):
        review_fixes.start_fix(
            review, position, "", workspace_owner(review.repository.workspace)
        )


@pytest.mark.parametrize("change", ["closed", "fork", "writes", "removed", "opt-out"])
def test_revoked_access_does_not_create_tasks(
    review: Run,
    github: GitHub,
    change: str,
) -> None:
    if change == "closed":
        github.state = pull_request(FIRST_SHA, "closed")
    elif change == "fork":
        github.state = github.state.model_copy(update={"head_repository": 99})
    elif change == "writes":
        review.repository.allow_github_writes = False
    elif change == "removed":
        review.job.removed_at = timezone.now()
    else:
        review.job.fix_skill_path = ""
    before = Task.objects.count()
    with pytest.raises(RunRefused):
        start(review)
    assert Task.objects.count() == before


@pytest.mark.parametrize(
    "change",
    [
        {"user": {"login": "stranger"}},
        {"body": "wrong marker"},
        {"in_reply_to_id": 9},
    ],
)
def test_only_the_original_bot_thread_can_be_fixed(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, Any],
) -> None:
    monkeypatch.setattr(
        review_fixes, "line_comments", lambda *args: [thread(review, github, **change)]
    )
    with pytest.raises(RunRefused, match="no longer on GitHub"):
        start(review)


def test_push_between_github_read_and_branch_fetch_is_refused(
    review: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(submissions, "skill_commit", lambda *args: "c" * 40)
    with pytest.raises(RunRefused, match="new commits"):
        start(review)


@pytest.mark.parametrize("line", [9, None])
def test_an_open_finding_can_be_fixed_after_a_push(
    review: Run, github: GitHub, monkeypatch: pytest.MonkeyPatch, line: int | None
) -> None:
    newest = "c" * 40
    github.state = pull_request(newest)
    # GitHub drops the line once a push changes it. The finding may still be open.
    monkeypatch.setattr(
        review_fixes, "line_comments", lambda *args: [thread(review, github, line=line)]
    )
    monkeypatch.setattr(submissions, "skill_commit", lambda *args: newest)
    fix = start(review)
    assert fix.commit_sha == newest
    assert fix.inputs.review_fix.head_sha == newest
    assert f"reported at {FIRST_SHA}" in fix.inputs.submission_input
    # The fixing skill still comes from the merged commit the reviewer used.
    assert fix.plan.job.skill_source.commit_sha == review.commit_sha


def test_source_failure_creates_no_task(
    review: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        submissions,
        "external_source",
        Mock(side_effect=RunRefused("Skill unavailable")),
    )
    before = Task.objects.count()
    with pytest.raises(RunRefused, match="Skill unavailable"):
        start(review)
    assert Task.objects.count() == before


def test_finding_endpoints_require_run_permission_and_workspace_membership(
    review: Run, client: Client
) -> None:
    owner = workspace_owner(review.repository.workspace)
    client.force_login(owner)
    other = make_workspace(owner=owner, name="Other", slug="other")
    url = f"/api/runs/{review.pk}/findings/2"
    assert (
        client.get(url, headers={"X-SecondShift-Workspace": other.slug}).status_code
        == 404
    )
    WorkspaceMembership.objects.filter(
        user=owner, workspace=review.repository.workspace
    ).update(role=WorkspaceMembership.Role.MEMBER)
    headers = {"X-SecondShift-Workspace": review.repository.workspace.slug}
    assert client.get(url, headers=headers).status_code == 403
    assert (
        client.post(
            url + "/fix", {}, content_type="application/json", headers=headers
        ).status_code
        == 403
    )


def test_a_push_while_the_fix_runs_prevents_publishing(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fix = completed_fix(review)
    publisher = Mock()
    monkeypatch.setattr(publishing, "publish_pull_request", publisher)
    monkeypatch.setattr(review_fix_delivery, "line_comments", lambda *args: [])
    posted = Mock(return_value="https://github.com/current/project/pull/7")
    monkeypatch.setattr(review_fix_delivery, "reply_to_comment", posted)
    github.state = pull_request("c" * 40)
    workflows.publish_pull_request_step(fix.pk)
    publisher.assert_not_called()
    # Publishing updates the thread itself, as a retried delivery ends here.
    assert "Review and retry" in posted.call_args.args[-1]
    draft = fix.deliveries.get(kind="pull_request")
    assert (draft.status, draft.message) == (
        "skipped",
        publishing.PULL_REQUEST_CHANGED,
    )
    # The thread offers a new fix. The old changes can't be published again.
    reply = review_fix_delivery.reply_body(fix)
    assert f"{draft.message} [Review and retry](" in reply
    assert f"/runs/{review.pk}?fix=2)" in reply
    [finding] = review_fixes.preview_finding(review, 2).findings
    assert (finding.existing_run_id, finding.retryable) == (fix.pk, True)
    monkeypatch.setattr(submissions, "skill_commit", lambda *args: "c" * 40)
    user = workspace_owner(review.repository.workspace)
    retry = review_fixes.start_fix(review, 2, "", user, [2], fix.pk)
    assert retry.started
    assert retry.run.commit_sha == "c" * 40


def test_a_failed_publication_keeps_its_own_retry(review: Run) -> None:
    fix = completed_fix(review)
    fix.deliveries.filter(kind="pull_request").update(
        status=RunDelivery.Status.FAILED, message="GitHub is down."
    )
    [finding] = review_fixes.preview_finding(review, 2).findings
    assert not finding.retryable
    assert "retry publication" in review_fix_delivery.reply_body(fix)


def completed_fix(review: Run) -> Run:
    fix = start(review)
    fix.status = Run.Status.SUCCEEDED
    fix.finished_at = timezone.now()
    fix.outputs = {
        "changes": {"path": store_run_text(fix, "patch").path, "file_count": 1}
    }
    fix.save()
    return fix


def test_lost_reply_is_found_on_retry_and_updated_after_publish_recovery(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fix = completed_fix(review)
    posted: list[GitHubComment] = []
    monkeypatch.setattr(review_fix_delivery, "line_comments", lambda *args: posted)

    def reply(token: str, repository: str, number: int, parent: int, body: str) -> str:
        posted.append(thread(review, github, id=43, in_reply_to_id=parent, body=body))
        raise GitHubError("Lost the reply")

    edited = Mock()
    monkeypatch.setattr(review_fix_delivery, "reply_to_comment", reply)
    monkeypatch.setattr(review_fix_delivery, "edit_review_comment", edited)
    review_fix_delivery.reply_to_finding(fix)
    assert fix.deliveries.get(kind="comment").status == "failed"
    workflows.comment_step(fix.pk)
    assert len(posted) == 1
    assert fix.deliveries.get(kind="comment").status == "delivered"
    draft = fix.deliveries.get(kind="pull_request")
    draft.status = RunDelivery.Status.DELIVERED
    draft.external_url = "https://github.com/current/project/pull/8"
    draft.save()
    workflows.comment_step(fix.pk)
    assert len(posted) == 1
    assert "/pull/8" in edited.call_args.args[-1]
    calls = edited.call_count
    workflows.comment_step(fix.pk)
    assert edited.call_count == calls


def test_publish_targets_original_branch_and_replies_with_draft(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fix = completed_fix(review)
    publisher = Mock(
        return_value=PublishedPullRequest(
            8, "https://github.com/current/project/pull/8"
        )
    )
    reply = Mock(
        return_value="https://github.com/current/project/pull/7#discussion_r43"
    )
    monkeypatch.setattr(publishing, "publish_pull_request", publisher)
    monkeypatch.setattr(review_fix_delivery, "line_comments", lambda *args: [])
    monkeypatch.setattr(review_fix_delivery, "reply_to_comment", reply)
    workflows.publish_pull_request_step(fix.pk)
    assert publisher.call_args.args[1] == FIRST_SHA
    assert publisher.call_args.args[-1].base == "fix"
    assert "/pull/8" in reply.call_args.args[-1]
    assert fix.deliveries.get(kind="comment").status == "delivered"


@pytest.mark.parametrize("fixer", ["../SKILL.md", "/tmp/SKILL.md", "fix.py", "Default"])
def test_fixer_must_be_a_repository_skill(fixer: str) -> None:
    with pytest.raises(ValidationError):
        JobManifest(
            name="Review",
            skill="review/SKILL.md",
            triggers=["github_pull_request"],
            comment_on_pull_request={"inline": True, "fix_with": fixer},
        )


@pytest.mark.parametrize("fixer", [FIX_SKILL, DEFAULT_FIXER])
def test_fixer_needs_inline_comments(fixer: str) -> None:
    with pytest.raises(ValidationError, match="inline"):
        JobManifest(
            name="Review",
            skill="review/SKILL.md",
            triggers=["github_pull_request"],
            comment_on_pull_request={"fix_with": fixer},
        )


def test_a_task_cannot_impersonate_a_fix_by_choosing_its_key(review: Run) -> None:
    fix = start(review)
    fix.input_snapshot = fix.inputs.model_copy(update={"review_fix": None}).stored()
    fix.save(update_fields=["input_snapshot"])
    with pytest.raises(RunRefused, match="unrelated task"):
        start(review)


def test_a_queued_fix_recovers_after_a_lost_queue_handoff(
    review: Run,
    monkeypatch: pytest.MonkeyPatch,
    django_capture_on_commit_callbacks: Any,
) -> None:
    monkeypatch.setattr(submissions, "enqueue_run", dispatch.enqueue_run)
    queue = Mock(side_effect=RuntimeError("Queue unavailable"))
    monkeypatch.setattr(dispatch, "queue_workflow", queue)
    with django_capture_on_commit_callbacks(execute=True):
        fix = start(review)
    fix.refresh_from_db()
    assert fix.status == Run.Status.QUEUED
    assert fix.dbos_workflow_id == ""
    assert fix.inputs.review_fix is not None
    expected = fix.queue_workflow_id
    monkeypatch.setattr(dispatch, "queue_workflow", lambda run: run.queue_workflow_id)
    assert dispatch.enqueue_run(fix) == expected
    assert start(review).pk == fix.pk


def test_a_crash_after_publication_is_recovered_after_a_new_push(
    review: Run, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    fix = completed_fix(review)
    # GitHub created the draft, then the worker died before saving the result.
    github.state = pull_request("c" * 40)
    opened = PublishedPullRequest(8, "https://github.com/current/project/pull/8")
    monkeypatch.setattr(publishing, "published_pull_request", lambda *args: opened)
    publisher = Mock()
    monkeypatch.setattr(publishing, "publish_pull_request", publisher)
    monkeypatch.setattr(review_fix_delivery, "line_comments", lambda *args: [])
    monkeypatch.setattr(
        review_fix_delivery,
        "reply_to_comment",
        lambda *args: "https://github.com/current/project/pull/7#discussion_r43",
    )
    workflows.publish_pull_request_step(fix.pk)
    publisher.assert_not_called()
    draft = fix.deliveries.get(kind="pull_request")
    assert (draft.status, draft.external_url) == ("delivered", opened.url)


def test_batch_uses_one_task_and_can_retry_the_same_selection(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    django_capture_on_commit_callbacks: Any,
) -> None:
    delivery = review.deliveries.get(kind="comment")
    delivery.line_comments.append({**delivery.line_comments[1], "body": "Also needed."})
    delivery.save(update_fields=["line_comments"])
    second = thread(
        review, github, id=44, body=finding_marker(review, 3) + "\nAlso needed."
    )
    threads = [thread(review, github), second]
    monkeypatch.setattr(review_fixes, "line_comments", lambda *args: threads)
    user = workspace_owner(review.repository.workspace)
    with django_capture_on_commit_callbacks(execute=True):
        fix = review_fixes.start_fix(review, 2, "", user, [3, 2]).run
    submissions.queue_fix_update.assert_called_once_with(fix.pk, Run.Status.QUEUED)
    preview = review_fixes.preview_finding(review, 3)
    assert [item.existing_run_id for item in preview.findings] == [fix.pk, fix.pk]
    assert fix.inputs.review_fix.comment_ids == (42, 44)
    assert "Also needed." in fix.inputs.submission_input
    assert fix.deliveries.filter(kind="pull_request").count() == 1
    assert review_fixes.start_fix(review, 2, "", user, [2, 3]).run.pk == fix.pk
    with pytest.raises(RunRefused, match="different fix"):
        start(review)
    with pytest.raises(RunRefused, match="opened no draft"):
        review_fixes.start_fix(review, 2, "", user, [2, 3], fix.pk)
    fix.status = Run.Status.FAILED
    fix.save(update_fields=["status"])
    retry = review_fixes.start_fix(review, 2, "", user, [2, 3], fix.pk)
    assert retry.started and retry.run.pk != fix.pk
    duplicate = review_fixes.start_fix(review, 2, "", user, [3, 2], fix.pk)
    assert not duplicate.started and duplicate.run.pk == retry.run.pk


def test_progress_replies_update_each_thread_with_agent_reported_checks(
    review: Run,
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fix = start(review)
    fix.input_snapshot = fix.inputs.model_copy(
        update={
            "review_fix": fix.inputs.review_fix.model_copy(
                update={"comment_ids": (42, 44)}
            ),
        }
    ).stored()
    fix.save(update_fields=["input_snapshot"])
    fix = Run.objects.get(pk=fix.pk)
    replies = []
    monkeypatch.setattr(review_fix_delivery, "line_comments", lambda *args: replies)

    def reply(token: str, repository: str, number: int, parent: int, body: str) -> str:
        replies.append(
            thread(review, github, id=parent + 50, in_reply_to_id=parent, body=body)
        )
        return f"https://github.com/current/project/pull/7#discussion_r{parent + 50}"

    edited = Mock()
    monkeypatch.setattr(review_fix_delivery, "reply_to_comment", reply)
    monkeypatch.setattr(review_fix_delivery, "edit_review_comment", edited)
    review_fix_delivery.reply_to_finding(fix)
    assert [item.reply_to for item in replies] == [42, 44]
    assert all("Fix requested" in item.body for item in replies)
    fix.status = Run.Status.RUNNING
    fix.save(update_fields=["status"])
    result = AgentResult.finished(
        fix, "Changes: Added locking.\nChecks: pytest passed (3 tests)."
    )
    workflows.finish_run_step(fix.pk, result.model_dump())
    draft = fix.deliveries.get(kind="pull_request")
    draft.status = RunDelivery.Status.DELIVERED
    draft.external_url = "https://github.com/current/project/pull/8"
    draft.save()
    review_fix_delivery.reply_to_finding(fix)
    assert len(replies) == 2
    assert [call.args[2] for call in edited.call_args_list] == [92, 94]
    assert all(
        "pytest passed (3 tests)" in call.args[3] for call in edited.call_args_list
    )
