"""What people already said on the pull request a run reviews.

The agent reads it as a file, so it does not repeat a point someone made, and
learns what people thought of its earlier review. Anyone can comment on a
public pull request, so only text from people who can push to the repository,
and from bots, is included.
"""

import json
import logging
import re
from collections.abc import Iterable
from typing import Any

from secondshift.github import conversation as github
from secondshift.github import credentials
from secondshift.github.conversation import (
    Account,
    Comment,
    LineComment,
    Review,
    Vote,
)
from secondshift.github.errors import GitHubError
from secondshift.repositories.github.access import (
    GitHubAccess,
    github_access,
    posting_account,
)
from secondshift.runs.artifacts import read_stored, store_conversation
from secondshift.runs.dao import update_run
from secondshift.runs.inputs import Conversation
from secondshift.runs.models import Run

logger = logging.getLogger(__name__)

# The newest ones are kept.
MAX_COMMENTS = 200
MAX_COMMENT_CHARS = 5_000
COMMENT_CUT = "\n[... comment cut by SecondShift ...]"
# Each person costs one request.
MAX_PEOPLE_CHECKED = 50
# How GitHub marks people who are part of the repository. It leaves out some
# who can push, so it only decides who is checked first.
KNOWN_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
REVIEW_STATES = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
RUN_MARKER = re.compile(r"<!-- run \d+ -->(?:<!-- finding \d+ -->)?")


def comment_marker(run: Run) -> str:
    """An invisible first line that says which job's comment this is."""
    return f"<!-- review by job {run.job_id} -->"


def line_comment_marker(run: Run) -> str:
    """Also says which run's it is, so a retry finds the ones already posted."""
    return f"{comment_marker(run)}<!-- run {run.pk} -->"


def finding_marker(run: Run, position: int) -> str:
    return f"{line_comment_marker(run)}<!-- finding {position} -->"


def without_marker(text: str, marker: str) -> str:
    text = text.removeprefix(marker)
    if found := RUN_MARKER.match(text):
        text = text[found.end() :]
    return text.lstrip()


def own(entry: Comment | Review, account: str, marker: str) -> bool:
    """Whether the job posted it. Anyone can write the marker, so the account
    decides too."""
    return (
        entry.user is not None
        and entry.user.login == account
        and (entry.body or "").startswith(marker)
    )


class Writers:
    """Which people can push to the repository, asked once for each."""

    def __init__(self, access: GitHubAccess) -> None:
        self.access = access
        self.known: dict[str, bool] = {}

    def include(self, user: Account | None) -> bool:
        if user is None or user.bot:
            return False
        if user.login not in self.known:
            if len(self.known) >= MAX_PEOPLE_CHECKED:
                return False
            self.known[user.login] = github.can_write(
                self.access.token, self.access.full_name, user.login
            )
        return self.known[user.login]


def run_conversation(run: Run, number: int) -> tuple[Conversation, bytes]:
    """The conversation, read from GitHub once and kept with the run.

    A retried session start must send the runner the same files, and people
    may have written more by then. A review can do without the conversation,
    so a failure is kept too and never fails the run.
    """
    if stored := run.inputs.conversation:
        return stored, read_stored(stored.path) if stored.path else b""
    content = b""
    try:
        access = github_access(run.repository, credentials.PULL_REQUESTS_READ)
        found = read_from_github(run, number, access)
        content = json.dumps(found, indent=2, ensure_ascii=False).encode()
        stored = Conversation(
            path=store_conversation(run, content),
            comments=entry_count(found),
            left_out=found["left_out"],
        )
    except GitHubError as error:
        # These messages never contain the token.
        stored = Conversation(problem=str(error))
    except Exception:
        logger.exception("reading the conversation for run %s failed", run.pk)
        content = b""
        stored = Conversation(problem="Reading it failed unexpectedly.")
    run.inputs = run.inputs.model_copy(update={"conversation": stored})
    update_run(run.pk, input_snapshot=run.inputs.stored())
    return stored, content


def entry_count(found: dict[str, Any]) -> int:
    return (
        len(found["comments"])
        + len(found["reviews"])
        + sum(len(thread["comments"]) for thread in found["threads"])
    )


def read_from_github(run: Run, number: int, access: GitHubAccess) -> dict[str, Any]:
    token, full_name = access.token, access.full_name
    account = posting_account(run.repository, token).name
    marker = comment_marker(run)
    writers = Writers(access)
    everything: list[Comment | Review] = [
        *github.comments(token, full_name, number),
        *github.line_comments(token, full_name, number),
        *(
            review
            for review in github.reviews(token, full_name, number)
            if review.submitted_at and (review.body or review.state in REVIEW_STATES)
        ),
    ]
    mine = [
        entry
        for entry in everything
        if isinstance(entry, Comment) and own(entry, account, marker)
    ]
    votes = {id(entry): github.votes(token, full_name, entry) for entry in mine}
    # Strangers must not use up the checks before people from the repository, or
    # before those who voted on the job's own findings.
    newest = sorted(everything, key=written_at, reverse=True)
    known = [entry.user for entry in newest if known_person(entry)]
    voters = [vote.user for cast in votes.values() for vote in cast]
    for user in (*known, *voters, *(entry.user for entry in newest)):
        writers.include(user)
    allowed = [
        entry
        for entry in everything
        if entry.user and (entry.user.bot or writers.include(entry.user))
    ]
    # The job edits its one comment with each review, so that one is as new as
    # its last edit.
    allowed.sort(
        key=lambda entry: (
            entry.updated_at.timestamp()
            if isinstance(entry, Comment) and id(entry) in votes
            else written_at(entry)
        )
    )
    kept = sorted(allowed[-MAX_COMMENTS:], key=written_at)

    def described(comment: Comment) -> dict[str, Any]:
        if id(comment) not in votes:
            return comment_details(comment)
        return own_details(comment, marker, votes[id(comment)], writers)

    return {
        "comments": [
            described(entry)
            for entry in kept
            if isinstance(entry, Comment) and not isinstance(entry, LineComment)
        ],
        "reviews": [
            review_details(entry) for entry in kept if isinstance(entry, Review)
        ],
        "threads": [
            {
                **place(thread[0]),
                "comments": [described(comment) for comment in thread],
            }
            for thread in threads(
                entry for entry in kept if isinstance(entry, LineComment)
            )
        ],
        "left_out": len(everything) - len(kept),
    }


def known_person(entry: Comment | Review) -> bool:
    return entry.association in KNOWN_ASSOCIATIONS


def written_at(entry: Comment | Review) -> float:
    written = entry.submitted_at if isinstance(entry, Review) else entry.created_at
    return written.timestamp() if written else 0.0


def threads(comments: Iterable[LineComment]) -> list[list[LineComment]]:
    found: dict[int, list[LineComment]] = {}
    for comment in comments:
        found.setdefault(comment.reply_to or comment.id, []).append(comment)
    return list(found.values())


def place(comment: LineComment) -> dict[str, Any]:
    """Where a thread is, in the version of the file it was written on."""
    return {
        "path": comment.path,
        "line": comment.line or comment.original_line,
        **({"before_the_change": True} if comment.side == "LEFT" else {}),
        **(
            {"outdated": True}
            if comment.line is None and comment.subject != "file"
            else {}
        ),
    }


def shortened(text: str) -> str:
    if len(text) <= MAX_COMMENT_CHARS:
        return text
    return text[:MAX_COMMENT_CHARS] + COMMENT_CUT


def author_details(user: Account | None) -> dict[str, Any]:
    assert user is not None
    return {"author": user.login, **({"bot": True} if user.bot else {})}


def review_details(review: Review) -> dict[str, Any]:
    assert review.submitted_at is not None
    return {
        **author_details(review.user),
        "state": review.state.lower(),
        "written_at": review.submitted_at.isoformat(),
        "text": shortened(review.body or ""),
    }


def comment_details(comment: Comment) -> dict[str, Any]:
    return {
        **author_details(comment.user),
        "written_at": comment.created_at.isoformat(),
        "text": shortened(comment.body or ""),
    }


def own_details(
    comment: Comment, marker: str, votes: list[Vote], writers: Writers
) -> dict[str, Any]:
    """The job's own comment, with what people who can push think of it."""
    return {
        **comment_details(comment),
        "yours": True,
        "updated_at": comment.updated_at.isoformat(),
        "votes": [
            {
                "person": vote.user.login,
                "vote": "up" if vote.content == "+1" else "down",
                # The comment said something else when they voted.
                **(
                    {"on_earlier_text": True}
                    if vote.created_at < comment.updated_at
                    else {}
                ),
            }
            for vote in votes
            if vote.user and writers.include(vote.user)
        ],
        "text": shortened(without_marker(comment.body or "", marker)),
    }
