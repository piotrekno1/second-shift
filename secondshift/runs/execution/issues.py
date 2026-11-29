"""Let the agent propose GitHub issues for SecondShift to open after the run.

The agent never holds a GitHub token. It searches the repository's issues
through SecondShift and only records proposals here. After a successful run, SecondShift opens them with a token for this one
repository, if an owner allows issues there.
"""

from dataclasses import asdict
from typing import Annotated, Any

from pydantic import Field
from pydantic_ai import ModelRetry, RunContext, Tool
from pydantic_ai.tools import ToolDefinition

from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.issues import MAX_TITLE_CHARS, same_title, search_issues
from secondshift.jobs.execution_plan import ExecutionPlan
from secondshift.repositories.github.access import github_access
from secondshift.runs.dao import (
    create_issue_proposal,
    get_run,
    proposed_issue,
    proposed_issue_count,
    proposed_issue_titles,
)
from secondshift.runs.execution.workspace_tools import WorkspaceToolDeps
from secondshift.runs.orchestration import durable

TOOL_NAME = "propose_issue"
# Long enough for steps to reproduce and a few log lines.
MAX_BODY_CHARS = 20_000

TitleArgument = Annotated[str, Field(min_length=1, max_length=MAX_TITLE_CHARS)]
BodyArgument = Annotated[str, Field(max_length=MAX_BODY_CHARS)]


SEARCH_TOOL = "find_issues"
SearchArgument = Annotated[str, Field(min_length=1, max_length=256)]


def issues_note(limit: int) -> str:
    """The prompt lines for runs that may propose issues."""
    return (
        f"Before each proposal, call {SEARCH_TOOL} to look for open and "
        "closed issues about the same problem. Skip a finding that already "
        "has one, and name that issue in your report. "
        f"Call {TOOL_NAME} once for each new issue worth filing, at most "
        f"{limit}. SecondShift opens them on GitHub after the run. Give each "
        "a specific title and a body "
        "someone can act on without this run. Start the body with how likely "
        "the problem is, what it costs when it happens, and how big the fix "
        "is: a small change to one place, or one that needs a design "
        "decision. A maintainer ranks issues by these and picks who fixes "
        "each. List them in your report as "
        "proposed, because they open only after you finish."
    )


def find_issues(
    ctx: RunContext[WorkspaceToolDeps], words: SearchArgument
) -> dict[str, Any]:
    """Search this repository's open and closed issues for some words."""
    return find_issues_step(ctx.deps.run_id, words)


@durable.step(name="secondshift.find_issues")
def find_issues_step(run_id: int, words: str) -> dict[str, Any]:
    """The search, recorded once, so a replayed run sees the same issues."""
    run = get_run(
        run_id,
        "job__repository__github_connection",
        "task__repository__github_connection",
    )
    repository = run.repository
    if not repository.is_github:
        return {"issues": [], "note": "This repository is not on GitHub."}
    try:
        access = github_access(repository, credentials.ISSUES_READ)
        found = search_issues(access.token, access.full_name, words)
    except GitHubError as error:
        # These messages never contain the token.
        return {"issues": [], "note": str(error)}
    return {"issues": [asdict(issue) for issue in found]}


def propose_issue(
    ctx: RunContext[WorkspaceToolDeps], title: TitleArgument, body: BodyArgument
) -> dict[str, Any]:
    """Propose a GitHub issue for this repository. It opens after the run."""
    if not ctx.tool_call_id:
        raise RuntimeError("The model tool call has no stable identifier.")
    title = " ".join(title.split())
    if not title:
        raise ModelRetry("Give the issue a title.")
    run_id = ctx.deps.run_id
    # A replayed call finds the proposal it already made.
    if proposed_issue(run_id, ctx.tool_call_id):
        return proposed(proposed_issue_count(run_id), ctx.deps.issue_limit)
    if any(same_title(item, title) for item in proposed_issue_titles(run_id)):
        return {
            "proposed": False,
            "note": "An issue with this title is already proposed in this run.",
        }
    if proposed_issue_count(run_id) >= ctx.deps.issue_limit:
        return {
            "proposed": False,
            "note": (
                f"This run has proposed the most issues it may, "
                f"{ctx.deps.issue_limit}. Put the rest in the report."
            ),
        }
    create_issue_proposal(run_id, ctx.tool_call_id, title, body.strip())
    return proposed(proposed_issue_count(run_id), ctx.deps.issue_limit)


def proposed(count: int, limit: int) -> dict[str, Any]:
    return {
        "proposed": True,
        "note": (
            f"Proposed {count} of at most {limit}. SecondShift opens it after the run."
        ),
    }


async def only_with_issues(
    ctx: RunContext[WorkspaceToolDeps], definition: ToolDefinition
) -> ToolDefinition | None:
    return definition if ctx.deps.issue_limit else None


def issue_tool() -> Tool[WorkspaceToolDeps]:
    return Tool(propose_issue, name=TOOL_NAME, prepare=only_with_issues)


def search_tool() -> Tool[WorkspaceToolDeps]:
    return Tool(find_issues, name=SEARCH_TOOL, prepare=only_with_issues)


def issue_labels(plan: ExecutionPlan) -> list[str]:
    """The labels the repository puts on every issue. The agent cannot add any."""
    return list(plan.issues.labels) if plan.issues else []


def issue_limit(plan: ExecutionPlan) -> int:
    """How many issues the plan lets the agent propose. Zero means none."""
    return plan.issues.max if plan.issues else 0
