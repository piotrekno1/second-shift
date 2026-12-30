"""Links to a run's page, and what SecondShift does to text it puts on GitHub."""

import re

from secondshift.github.urls import blob_url
from secondshift.runner_protocol.sandbox import (
    SANDBOX_PULL_REQUEST_DIR,
    SANDBOX_WORKSPACE_DIR,
)
from secondshift.runs.models import Run
from secondshift.workspaces.links import reachable_from_github, workspace_url

# A Markdown link to a repository file in the sandbox, such as
# [a.py](/workspace/a.py:3).
SANDBOX_LINK = re.compile(
    r"\[([^\]\n]*)\]\("
    rf"(?:{re.escape(SANDBOX_WORKSPACE_DIR)}|{re.escape(SANDBOX_PULL_REQUEST_DIR)}/files)"
    r"/([^)\s]+)\)"
)


def run_url(run: Run) -> str:
    return workspace_url(run.task.repository.workspace.slug, f"/runs/{run.pk}")


def run_reference(run: Run) -> str:
    """The run as GitHub Markdown. Never "#N", which GitHub links to an issue."""
    name = f"run {run.pk}"
    return f"[{name}]({run_url(run)})" if reachable_from_github() else name


def attribution_footer(action: str, run: Run) -> str:
    """Such as "Opened by SecondShift from run 12 at 1a2b3c4d5e6f."."""
    return (
        f"{action} by SecondShift from {run_reference(run)} at {run.commit_sha[:12]}."
    )


def skill_link(run: Run) -> str:
    """The skill as this job's run used it, or empty when it isn't a file on GitHub.

    The repository's own manifest names a job's skill. Nothing there names a
    task's, which may be in a private repository, so a task gets no link.
    """
    job = run.plan.job
    repository = run.repository
    if run.job_id is None or not job.skill_path:
        return ""
    if source := job.skill_source:
        url = blob_url(source.repository, source.commit_sha, job.skill_path)
    elif repository.is_github:
        url = blob_url(repository.full_name, run.commit_sha, job.skill_path)
    else:
        return ""
    return f"[skill]({url})"


def run_footer(action: str, run: Run) -> str:
    """The attribution, then the job, such as "Job: `Docs drift` ([skill](…))."."""
    attribution = attribution_footer(action, run)
    if run.job_id is None:
        return attribution
    # A name comes from a repository file. As code it can't mention or link anything.
    name = " ".join(run.display_name.replace("`", "'").split())
    skill = f" ({link})" if (link := skill_link(run)) else ""
    return f"{attribution} Job: `{name}`{skill}."


def repository_paths(report: str) -> str:
    """Links to sandbox files as repository paths, such as `a.py:3`.

    Agents link the files they changed by their path in the sandbox. On
    GitHub such a link leads nowhere, and the diff shows the files anyway.
    Link text other than the file's name stays in front of the path.
    """

    def path(match: re.Match[str]) -> str:
        text, target = match[1].strip(), match[2]
        name = target.split(":")[0].rsplit("/", 1)[-1]
        return f"`{target}`" if text in ("", name, target) else f"{text} (`{target}`)"

    return SANDBOX_LINK.sub(path, report)
