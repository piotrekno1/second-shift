import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote, unquote, urlencode

from django.conf import settings

from secondshift.connections.models import Connection
from secondshift.jobs.execution_plan import (
    AgentPlan,
    ExecutionChoice,
    ExecutionPlan,
    JobPlan,
    PlanLimits,
    RepositoryPlan,
    RunnerPlan,
)
from secondshift.jobs.models import Job
from secondshift.repositories.models import Repository
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import opened_issues, run_delivery
from secondshift.runs.execution.consent import approved_connection
from secondshift.runs.links import run_url
from secondshift.runs.models import Run, RunDelivery, Task
from secondshift.runs.outputs import SavedFile
from secondshift.runs.reporting.collection import plural
from secondshift.runs.reporting.slack_markup import slack_markup
from secondshift.workspaces.access import WORKSPACE_PARAMETER
from secondshift.workspaces.models import Workspace

STATUS_LABELS = {
    Run.Status.SUCCEEDED: "succeeded",
    Run.Status.FAILED: "failed",
    Run.Status.CANCELED: "was canceled",
}
# Plain emoji, so the marker shows the same in Slack, Mattermost and Discord.
STATUS_MARKS = {
    Run.Status.SUCCEEDED: "✅",
    Run.Status.FAILED: "❌",
    Run.Status.CANCELED: "⏹️",
}
# A Markdown link to a file the agent saved, such as [report](/outputs/a.csv).
OUTPUT_LINK = re.compile(r"\[([^\]\n]+)\]\(/outputs/([^)\s]+)\)")


def notification_targets(run: Run) -> list[int]:
    """Connections authorized when the run was planned and still approved now."""
    return sorted(
        connection.pk
        for capability in run.plan.capabilities
        if capability.kind == Connection.Kind.NOTIFICATION
        and (connection := approved_connection(run, capability)) is not None
    )


def run_report_payload(run: Run) -> dict[str, Any]:
    url = run_url(run)
    return {
        "event": "run.finished",
        # Slack, Mattermost and Discord (/slack URLs) render this field directly.
        "text": run_report_text(run, url),
        "run": {
            "id": run.pk,
            "status": run.status,
            "summary": run.summary,
            "commit_sha": run.commit_sha,
            "scheduled_for": run.scheduled_for.isoformat(),
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "url": url,
        },
        "job": {
            "key": run.job_key,
            "name": run.display_name,
        },
        "repository": {"full_name": run.repository.full_name},
        "pull_request": pull_request_link(run),
        "issues": issue_links(run),
        # Names and sizes only. The files open from the run, after sign-in.
        "outputs": {
            "changed_files": changed_file_count(run),
            "saved_files": [
                {"name": item.name, "size_bytes": item.size_bytes}
                for item in saved_files(run)
            ],
        },
    }


def pull_request_link(run: Run) -> dict[str, str] | None:
    if not run.plan.pull_request:
        return None
    delivery = run_delivery(run, RunDelivery.Kind.PULL_REQUEST, delivered=True)
    return {"url": delivery.external_url} if delivery else None


def pull_request_line(run: Run) -> str:
    """The draft's link, or why there is none, for runs that asked for one."""
    if not run.plan.pull_request:
        return ""
    delivery = run_delivery(run, RunDelivery.Kind.PULL_REQUEST)
    if delivery is None:
        return ""
    if delivery.status == RunDelivery.Status.DELIVERED:
        return f"<{delivery.external_url}|Review the draft pull request>"
    if delivery.status == RunDelivery.Status.SKIPPED:
        return f"No draft pull request. {delivery.message}".strip()
    if delivery.status == RunDelivery.Status.FAILED:
        return f"The draft pull request could not open. {delivery.message}".strip()
    return ""


def has_issues(run: Run) -> bool:
    return run.plan.issues is not None


def issue_links(run: Run) -> list[dict[str, Any]] | None:
    """The issues the run opened on GitHub. None if it did not ask to."""
    if not has_issues(run):
        return None
    return [
        {
            "number": issue.number,
            "title": issue.title,
            "url": issue.url,
        }
        for issue in opened_issues(run)
    ]


def slack_text(text: str) -> str:
    """Escape the characters Slack reads as markup, so a title stays text."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def issues_line(run: Run) -> str:
    """Each issue's link, or why none opened, for runs that asked for issues."""
    if not has_issues(run):
        return ""
    delivery = run_delivery(run, RunDelivery.Kind.ISSUES)
    if delivery is None or delivery.status in {
        RunDelivery.Status.PENDING,
        RunDelivery.Status.RETRYING,
    }:
        return ""
    if delivery.status == RunDelivery.Status.SKIPPED:
        return f"No issues opened. {delivery.message}".strip()
    lines = [
        delivery.message
        if delivery.status == RunDelivery.Status.DELIVERED
        else f"Some issues could not open. {delivery.message}".strip()
    ]
    for issue in opened_issues(run):
        lines.append(f"• <{issue.url}|#{issue.number} {slack_text(issue.title)}>")
    return "\n".join(lines)


def changed_file_count(run: Run) -> int:
    return run.collected.changes.kept_file_count if run.collected else 0


def saved_files(run: Run) -> tuple[SavedFile, ...]:
    return run.collected.files if run.collected else ()


def outputs_line(run: Run) -> str:
    parts = []
    if count := changed_file_count(run):
        parts.append(plural(count, "changed file"))
    if files := saved_files(run):
        parts.append(plural(len(files), "saved file"))
    return " · ".join(parts)


def link_saved_files(run: Run, text: str) -> str:
    """Point links to saved files at their download. Opening one needs a sign-in."""
    saved = {item.name for item in saved_files(run)}
    base = f"{settings.FRONTEND_URL.rstrip('/')}/api/runs/{run.pk}/saved-files/"
    # The link opens in a browser, which cannot name the workspace in a header.
    workspace = urlencode({WORKSPACE_PARAMETER: run.task.repository.workspace.slug})

    def replace(match: re.Match[str]) -> str:
        name = unquote(match.group(2))
        if name not in saved:
            return match.group(0)
        # | and > would end Slack's link syntax early.
        label = re.sub(r"[|<>]", "", match.group(1)).strip() or name
        return f"<{base}{quote(name)}?{workspace}|{label}>"

    return OUTPUT_LINK.sub(replace, text)


def run_report_text(run: Run, run_url: str) -> str:
    """Status first, then the summary, then the link, with blank lines between."""
    status = STATUS_LABELS.get(run.status, run.status)
    mark = STATUS_MARKS.get(run.status, "•")
    summary = slack_markup(link_saved_files(run, run.summary.strip())) or "No summary."
    lines = [
        f"{mark} {run.display_name} {status} · {run.repository.full_name}",
        summary,
    ]
    if outputs := outputs_line(run):
        lines.append(outputs)
    if pull_request := pull_request_line(run):
        lines.append(pull_request)
    if issues := issues_line(run):
        lines.append(issues)
    # Slack link syntax. Mattermost and Discord /slack webhooks accept it.
    lines.append(f"<{run_url}|Open run #{run.pk}>")
    return "\n\n".join(lines)


def sample_plan(job: Job, commit_sha: str) -> ExecutionPlan:
    """A plan that opens nothing, for the sample run."""
    return ExecutionPlan(
        execution=ExecutionChoice(
            backend=AgentBackend.PYDANTIC, label="", ready=True, problem=""
        ),
        ready=True,
        agent=AgentPlan(
            limits=PlanLimits(
                max_turns=1,
                max_tool_calls=1,
                max_tool_result_chars=1,
                token_budget=1,
                timeout_seconds=1,
            ),
            tools=(),
        ),
        job=JobPlan(key=job.key, skill_path="", config_hash=""),
        repository=RepositoryPlan(
            full_name=job.repository.full_name, config_sha=commit_sha
        ),
        runner=RunnerPlan(network_policy="none", collect_changes=False),
        pull_request=None,
        issues=None,
        model=None,
        capabilities=(),
    )


def sample_run_report_payload() -> dict[str, Any]:
    """What a webhook receives after a run, built from made-up records.

    It uses the same code as real deliveries, so the sample cannot drift.
    """
    finished_at = datetime(2026, 10, 26, 9, 4, tzinfo=UTC)
    repository = Repository(full_name="acme/web", workspace=Workspace(slug="acme"))
    job = Job(key="weekly-review", name="Weekly review", repository=repository)
    run = Run(
        pk=128,
        job=job,
        task=Task(repository=repository),
        started_by=RunStart.SCHEDULE,
        status=Run.Status.SUCCEEDED,
        summary="Found 2 stale setup steps in README.md. Details are in the report.",
        commit_sha="8f3c9d2" * 5 + "8f3c9",
        scheduled_for=finished_at - timedelta(minutes=4),
        finished_at=finished_at,
        outputs={"files": [{"name": "stale-steps.csv", "path": "", "size_bytes": 182}]},
        execution_plan=sample_plan(job, "8f3c9d2" * 5 + "8f3c9").stored(),
    )
    return run_report_payload(run)
