"""Let the agent submit the review that SecondShift posts on the pull request.

Only what it submits is posted. Models sometimes think out loud in their last
message, and nobody should read that in a pull request.
"""

from typing import Annotated, Any

from pydantic import Field
from pydantic_ai import ModelRetry, RunContext, Tool
from pydantic_ai.tools import ToolDefinition

from secondshift.runs.dao import get_run, save_submitted_review
from secondshift.runs.execution.workspace_tools import WorkspaceToolDeps
from secondshift.runs.line_comments import (
    MAX_LINE_COMMENTS,
    LineComment,
    full_review,
    placement_problems,
)
from secondshift.runs.models import Run

TOOL_NAME = "submit_review"
LINE_TOOL_NAME = "submit_line_review"
# Leaves room for the footer in GitHub's comment limit.
MAX_REVIEW_CHARS = 60_000

ReviewArgument = Annotated[str, Field(min_length=1, max_length=MAX_REVIEW_CHARS)]
CommentsArgument = Annotated[list[LineComment], Field(max_length=MAX_LINE_COMMENTS)]

REVIEW_NOTE = f"""When the review is ready, call {TOOL_NAME} once with its full text in Markdown.
SecondShift posts that text as a comment on the pull request and adds the commit
and the run. Nothing else you write is posted, so what these instructions ask you to
say in the report belongs in the review. Write it for the author:
- Start with the findings, the most important first, in one short bullet per problem.
  If these instructions ask for a verdict or a summary, put it above them in one sentence.
- Name files by their path in the repository and check the line, such as src/app.py:12.
- List problems in code the pull request does not change last, under "Already in the code".
- Include only what the author should act on or decide. If there is nothing, say so in one sentence.
- Use no title, headings or horizontal rules."""

LINE_REVIEW_NOTE = f"""When the review is ready, call {LINE_TOOL_NAME} once with everything in it.
SecondShift posts each of its comments on the line it names, and the review text as
one comment on the pull request with the commit and the run. Nothing else you write is
posted, so what these instructions ask you to say in the report belongs there. Write
it for the author:
- Give each problem on a line the diff shows its own comment, at most {MAX_LINE_COMMENTS}. Two
  problems on one line are two comments, unless one fix solves both. Take the line
  number from the new version of the file. For a removed line, set removed and use
  its old number.
- Start each comment with the problem in one short bold sentence. Then say when it
  goes wrong, in one or two short sentences.
- When new code for exactly the commented lines is the whole fix, and you are sure
  of it, put that code in replacement. Set start_line and line to cover every line
  it replaces. The author sees it right below the comment, so the comment itself
  doesn't give the fix, in words or in code.
- Without a replacement, end the comment with how to fix it. Put code longer than
  one line in a code block.
- Start the review text with one or two sentences that sum up the result. Don't
  repeat the comments there.
- Then list problems that fit no shown line, in one short bullet each with the file
  and line, such as src/app.py:12. Put those in code the pull request does not
  change last, under "Already in the code".
- Your comments from earlier reviews stay on the pull request. Don't comment again
  on a problem that has one. In the review text, say in a few words each what is
  fixed since then and what is still open, without explaining the fix again.
- Write about the code, not about your comments. Say nothing about a finding you
  drop, not even that you drop it.
- Include only what the author should act on or decide. If there is nothing, say so
  in one sentence and send no comments.
- Use no title, headings or horizontal rules."""


def submits_review(run: Run) -> bool:
    """Whether the run's review is posted on its pull request."""
    return run.plan.comment_on_pull_request and run.inputs.pull_request is not None


def comments_on_lines(run: Run) -> bool:
    """Whether the review may also have comments on changed lines."""
    return submits_review(run) and run.plan.comments_on_lines


def review_note(run: Run) -> str:
    if not submits_review(run):
        return ""
    return LINE_REVIEW_NOTE if comments_on_lines(run) else REVIEW_NOTE


def submit_review(
    ctx: RunContext[WorkspaceToolDeps], review: ReviewArgument
) -> dict[str, Any]:
    """Submit the finished review. SecondShift posts it on the pull request
    after the run. Submitting again replaces it."""
    return submitted(ctx.deps.run_id, review, [])


def submit_line_review(
    ctx: RunContext[WorkspaceToolDeps],
    review: ReviewArgument,
    comments: CommentsArgument,
) -> dict[str, Any]:
    """Submit the finished review: its text, and comments on changed lines.
    SecondShift posts both on the pull request after the run. Submitting again
    replaces all of it."""
    problems = placement_problems(get_run(ctx.deps.run_id), comments)
    if len(full_review(review, comments)) > MAX_REVIEW_CHARS:
        problems.append("The review and its comments are too long together.")
    if problems:
        return {
            "submitted": False,
            "problems": problems,
            "note": "Nothing was submitted. Fix these and submit all of it again.",
        }
    return submitted(ctx.deps.run_id, review, comments)


def submitted(run_id: int, review: str, comments: list[LineComment]) -> dict[str, Any]:
    review = review.strip()
    if not review:
        raise ModelRetry("Write the review.")
    save_submitted_review(
        run_id, review, [comment.model_dump(mode="json") for comment in comments]
    )
    return {
        "submitted": True,
        "note": "SecondShift posts it after the run. Finish with one short sentence.",
    }


async def only_with_review(
    ctx: RunContext[WorkspaceToolDeps], definition: ToolDefinition
) -> ToolDefinition | None:
    wanted = ctx.deps.review and not ctx.deps.line_comments
    return definition if wanted else None


async def only_with_line_comments(
    ctx: RunContext[WorkspaceToolDeps], definition: ToolDefinition
) -> ToolDefinition | None:
    return definition if ctx.deps.review and ctx.deps.line_comments else None


def review_tool() -> Tool[WorkspaceToolDeps]:
    return Tool(submit_review, name=TOOL_NAME, prepare=only_with_review)


def line_review_tool() -> Tool[WorkspaceToolDeps]:
    return Tool(
        submit_line_review, name=LINE_TOOL_NAME, prepare=only_with_line_comments
    )
