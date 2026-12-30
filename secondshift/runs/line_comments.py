"""A review's comments on changed lines, and where they may go.

GitHub takes a comment only on a line its diff shows, and refuses the whole
review otherwise. So the lines are kept when the changes are packed, and each
comment is checked against them when the agent submits it.
"""

import json
import re
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Any

from pydantic import BaseModel, Field

from secondshift.repositories.changes import Changes
from secondshift.runs.artifacts import read_stored
from secondshift.runs.dao import run_delivery
from secondshift.runs.models import Run, RunDelivery

MAX_LINE_COMMENTS = 20
MAX_LINE_COMMENT_CHARS = 5_000
MAX_REPLACEMENT_CHARS = 5_000
# How GitHub marks code it offers to commit in place of the commented lines.
SUGGESTION = "suggestion"
# Its line number is from the version before the change.
REMOVED = " (removed)"
BACKTICKS = re.compile(r"`{3,}")
HUNK = re.compile(rb"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,(\d+))? @@")

LineNumber = Annotated[int, Field(ge=1)]
# First and last line, both included.
LineRange = tuple[int, int]


class Side(StrEnum):
    """Which version of the file, as GitHub names them."""

    BEFORE = "LEFT"
    AFTER = "RIGHT"


class LineComment(BaseModel):
    path: str = Field(min_length=1, description="The file's path in the repository.")
    line: LineNumber = Field(description="The line, or the last one of several.")
    start_line: LineNumber | None = Field(
        default=None, description="The first line, for a problem that spans several."
    )
    removed: bool = Field(
        default=False,
        description="True for a line the change removes, numbered as before the change.",
    )
    body: str = Field(
        min_length=1,
        max_length=MAX_LINE_COMMENT_CHARS,
        description=(
            "What goes wrong, in Markdown. How to fix it too, unless replacement "
            "shows it."
        ),
    )
    replacement: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_REPLACEMENT_CHARS,
        description=(
            "The exact code to put in place of all the lines from start_line to "
            "line, with its indentation and no fence. The author can commit it "
            "with one click. Leave it out if the fix needs changes anywhere else."
        ),
    )

    @property
    def side(self) -> Side:
        return Side.BEFORE if self.removed else Side.AFTER

    @property
    def first_line(self) -> int:
        return self.line if self.start_line is None else self.start_line

    @property
    def place(self) -> str:
        lines = (
            f"{self.line}"
            if self.first_line == self.line
            else f"{self.first_line}-{self.line}"
        )
        return f"{self.path}:{lines}"

    @property
    def suggestion(self) -> str:
        """The replacement as a change GitHub offers to commit, or an empty string."""
        return "" if self.replacement is None else fenced(self.replacement, SUGGESTION)

    @property
    def plain_text(self) -> str:
        """The comment where nothing can be committed, such as in the run's report."""
        if self.replacement is None:
            return self.body
        return f"{self.body}\n\nReplace it with:\n\n{fenced(self.replacement)}"


def fenced(code: str, language: str = "") -> str:
    """The code as a Markdown block. Backticks in it can't end the block early."""
    longest = max((len(run) for run in BACKTICKS.findall(code)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}{language}\n{code.rstrip('\n')}\n{fence}"


# Path, then side, then the lines a comment may be on.
DiffLines = dict[str, dict[Side, list[LineRange]]]


def diff_lines(changes: Changes) -> DiffLines:
    """The lines the diff shows: changed ones, and the unchanged ones around them.

    GitHub also shows a single line left between two hunks. That one is missing
    here, so GitHub takes every line listed.
    """
    return {
        file.change.path: file_lines(file.diff)
        for file in changes.files
        # A path that is not valid text can't be named in a comment.
        if file.diff and file.change.path.isprintable()
    }


def file_lines(diff: bytes) -> dict[Side, list[LineRange]]:
    removed: list[int] = []
    after: list[LineRange] = []
    before_line = 0
    # Only a hunk's lines count, not the file header, which has --- and +++.
    in_hunk = False
    for line in diff.split(b"\n"):
        if header := HUNK.match(line):
            in_hunk = True
            before_line, start = int(header[1]), int(header[2])
            count = 1 if header[3] is None else int(header[3])
            if count:
                after.append((start, start + count - 1))
        elif line.startswith(b"diff --git "):
            in_hunk = False
        elif in_hunk and line.startswith(b"-"):
            removed.append(before_line)
            before_line += 1
        elif in_hunk and line.startswith(b" "):
            before_line += 1
    return {Side.BEFORE: ranges(removed), Side.AFTER: after}


def ranges(lines: list[int]) -> list[LineRange]:
    """Neighbouring lines as one range each."""
    if not lines:
        return []
    starts = [lines[0]]
    ends = []
    for earlier, later in pairwise(lines):
        if later != earlier + 1:
            ends.append(earlier)
            starts.append(later)
    return list(zip(starts, [*ends, lines[-1]], strict=True))


def commented_places(conversation: bytes) -> set[tuple[str, int, bool]]:
    """Where the job has a thread that still fits the code, resolved or not."""
    if not conversation:
        return set()
    return {
        (thread["path"], thread["line"], bool(thread.get("before_the_change")))
        for thread in json.loads(conversation)["threads"]
        if not thread.get("outdated")
        and any(comment.get("yours") for comment in thread["comments"])
    }


def placement_problems(run: Run, comments: list[LineComment]) -> list[str]:
    """What stops each comment from going on its line, for the agent to fix."""
    pull_request = run.inputs.pull_request
    path = pull_request.diff_lines_path if pull_request else ""
    shown: dict[str, Any] = json.loads(read_stored(path)) if path else {}
    conversation = run.inputs.conversation
    taken = commented_places(
        read_stored(conversation.path) if conversation and conversation.path else b""
    )
    problems = []
    for comment in comments:
        if problem := placement_problem(comment, shown, taken):
            problems.append(f"{comment.place}: {problem}")
    return problems


def placement_problem(
    comment: LineComment, shown: dict[str, Any], taken: set[tuple[str, int, bool]]
) -> str:
    if comment.path not in shown:
        return "the diff does not show this file. Put it in the review text."
    if comment.first_line > comment.line:
        return "start_line is after line."
    allowed = shown[comment.path][comment.side]
    if not any(
        first <= comment.first_line and comment.line <= last for first, last in allowed
    ):
        listed = ", ".join(f"{first}-{last}" for first, last in allowed[:20])
        kind = "removed lines" if comment.removed else "lines"
        return (
            f"the diff does not show it. Its {kind} there: {listed or 'none'}. "
            "Use one of them, or put it in the review text."
        )
    if (comment.path, comment.line, comment.removed) in taken:
        return (
            "you already have a comment on this line. Leave this one out if it "
            "is the same problem, or put it in the review text."
        )
    if comment.removed and comment.replacement is not None:
        return "a removed line can't have a replacement. Say how to fix it instead."
    if f"```{SUGGESTION}" in comment.body:
        return "put the suggested code in replacement, not in the body."
    return ""


def full_review(review: str, comments: list[LineComment]) -> str:
    """The review with its line comments as a list, for readers of plain text."""
    # Later lines of a comment stay inside its bullet.
    listed = [
        f"- `{comment.place}`{REMOVED if comment.removed else ''}: "
        + comment.plain_text.replace("\n", "\n  ")
        for comment in comments
    ]
    return "\n\n".join((review, "\n".join(listed))) if listed else review


def submitted_comments(delivery: RunDelivery) -> list[LineComment]:
    return [LineComment.model_validate(item) for item in delivery.line_comments]


def submitted_report(run: Run) -> str:
    """Everything the agent submitted, or an empty string."""
    if run.inputs.review_fix:
        # For a fix, the comment delivery body stores the thread reply.
        return ""
    delivery = run_delivery(run, RunDelivery.Kind.COMMENT)
    if delivery is None:
        return ""
    return full_review(delivery.body, submitted_comments(delivery))
