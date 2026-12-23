"""Let the agent submit the review that SecondShift posts on the pull request.

Only what it submits is posted. Models sometimes think out loud in their last
message, and nobody should read that in a pull request.
"""

from typing import Annotated, Any

from pydantic import Field
from pydantic_ai import ModelRetry, RunContext, Tool
from pydantic_ai.tools import ToolDefinition

from secondshift.runs.dao import save_submitted_review
from secondshift.runs.execution.workspace_tools import WorkspaceToolDeps
from secondshift.runs.models import Run

TOOL_NAME = "submit_review"
# Leaves room for the footer in GitHub's comment limit.
MAX_REVIEW_CHARS = 60_000

ReviewArgument = Annotated[str, Field(min_length=1, max_length=MAX_REVIEW_CHARS)]

REVIEW_NOTE = f"""When the review is ready, call {TOOL_NAME} once with its full text in Markdown.
SecondShift posts that text as a comment on the pull request and adds the commit
and the run. Nothing else you write is posted, so what these instructions ask you to
say in the report belongs in the review. Write it for the author:
- Start with the findings, the most important first, in one short bullet per problem.
- Name files by their path in the repository and check the line, such as src/app.py:12.
- List problems in code the pull request does not change last, under "Already in the code".
- Include only what the author should act on or decide. If there is nothing, say so in one sentence.
- Use no title, headings or horizontal rules."""


def submits_review(run: Run) -> bool:
    """Whether the run's review is posted on its pull request."""
    return run.plan.comment_on_pull_request and run.inputs.pull_request is not None


def submit_review(
    ctx: RunContext[WorkspaceToolDeps], review: ReviewArgument
) -> dict[str, Any]:
    """Submit the finished review. SecondShift posts it on the pull request
    after the run. Submitting again replaces it."""
    review = review.strip()
    if not review:
        raise ModelRetry("Write the review.")
    save_submitted_review(ctx.deps.run_id, review)
    return {
        "submitted": True,
        "note": "SecondShift posts it after the run. Finish with one short sentence.",
    }


async def only_with_review(
    ctx: RunContext[WorkspaceToolDeps], definition: ToolDefinition
) -> ToolDefinition | None:
    return definition if ctx.deps.review else None


def review_tool() -> Tool[WorkspaceToolDeps]:
    return Tool(submit_review, name=TOOL_NAME, prepare=only_with_review)
