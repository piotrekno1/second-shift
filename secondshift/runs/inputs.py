"""What a run was given beyond its plan, as stored in Run.input_snapshot."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

# The subject of a run about pull request 7 is "pull/7".
PULL_REQUEST_SUBJECT = "pull"


class Record(BaseModel):
    model_config = ConfigDict(frozen=True)


class Payload(Record):
    """The stored request body that started a triggered run."""

    path: str
    size_bytes: int
    kept_bytes: int
    truncated: bool


@dataclass(frozen=True)
class RunRequest:
    """What a trigger received, and how to tell it from other requests."""

    body: bytes
    # Requests with the same key are the same event.
    repeat_key: str | None = None
    # What the request is about, such as one pull request. A job has at most
    # one run going and one request waiting for each subject.
    subject: str = ""
    # When it happened, if the sender says. Deliveries can arrive out of order.
    occurred_at: datetime | None = None
    # Off when someone asked for a review without posting it.
    comment: bool = True


class HistoryFile(Record):
    """An earlier run's saved file, where the sandbox shows it."""

    path: str
    size_bytes: int


class HistoryFiles(Record):
    files: tuple[HistoryFile, ...] = ()
    # How many older files the size limit left out.
    left_out: int = 0


class PullRequestPayload(Record):
    """The pull request a run reviews, as its stored payload holds it."""

    number: int
    # The author's own text.
    title: str = ""
    description: str = ""
    base_sha: str
    head_sha: str


class PullRequestFiles(Record):
    """The pull request's changes the sandbox got."""

    number: int
    head_sha: str
    changed: int
    # How many changed files the size limits left out.
    left_out: int = 0
    # The stored list of lines a comment may be on, for runs that comment there.
    diff_lines_path: str = ""


class Conversation(Record):
    """What people wrote on the pull request, as the first attempt read it."""

    # The stored file. Empty when it could not be read.
    path: str = ""
    comments: int = 0
    # Comments from people who cannot push to the repository, and the oldest
    # ones past the limit.
    left_out: int = 0
    # Why it could not be read.
    problem: str = ""


class ReviewFix(Record):
    """The original GitHub thread and the commit the author agreed to fix."""

    number: int
    head_sha: str
    review_id: int
    positions: tuple[int, ...]
    comment_ids: tuple[int, ...]
    retry_run_id: int | None = None
    instructions: str = ""
    # SecondShift's own fixing instructions, as this run got them. Empty when
    # the repository names a fixing skill.
    default_instructions: str = ""


class RunInput(Record):
    review_fix: ReviewFix | None = None
    # The earlier runs whose reports the agent reads, newest first.
    history_run_ids: tuple[int, ...] = ()
    history_files: HistoryFiles | None = None
    payload: Payload | None = None
    pull_request: PullRequestFiles | None = None
    conversation: Conversation | None = None
    # The sender's key, so a repeated delivery finds this run.
    repeat_key: str | None = None
    # The other fields of the RunRequest. None when no trigger started the run.
    subject: str | None = None
    occurred_at: datetime | None = None
    # An ad hoc task's name, definition, input and requested revision.
    name: str = ""
    definition: dict[str, Any] | None = None
    submission_input: str = ""
    requested_revision: str | None = None

    @property
    def subject_pull_request(self) -> int | None:
        """The number in a pull request's subject. A webhook's sender chooses
        its subject, so ask only about runs that no webhook started."""
        kind, _, number = (self.subject or "").partition("/")
        return (
            int(number) if kind == PULL_REQUEST_SUBJECT and number.isdigit() else None
        )

    def stored(self) -> dict[str, Any]:
        """The JSON saved on the run. Queries read repeat_key, subject and name."""
        return self.model_dump(mode="json", exclude_defaults=True)
