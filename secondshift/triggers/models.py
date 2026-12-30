import secrets

from django.db import models
from encrypted_model_fields.fields import EncryptedTextField

from secondshift.github.statuses import CommitState, CommitStatus
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.runs.models import Run


def new_public_id() -> str:
    return secrets.token_urlsafe(24)


class JobTrigger(models.Model):
    """What the dashboard keeps for one trigger kind of one job.

    The repository names the kind, and pausing the job stops it. A webhook has
    a row once someone creates its URL and secret. GitHub pull requests get one
    with the first event or look, since they need no secret of their own.
    """

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="job_triggers")
    kind = models.CharField(
        max_length=32,
        choices=[(item.value, item.value.title()) for item in TriggerKind],
    )
    # The last part of the trigger's URL. Random, so it reveals nothing.
    public_id = models.CharField(max_length=64, unique=True, default=new_public_id)
    # Encrypted, not hashed: checking an HMAC signature needs the secret itself.
    secret = EncryptedTextField()
    # The owner's cap on runs this trigger starts per hour. Empty uses the
    # server default.
    max_runs_per_hour = models.PositiveIntegerField(null=True, blank=True)
    secret_rotated_at = models.DateTimeField()
    # For pull requests the worker looks for itself: the last commit seen of each
    # open one, by number. Null until the first look.
    seen_commits = models.JSONField(null=True, blank=True)
    # Why the last look failed, or empty.
    check_error = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job", "kind"], name="unique_job_trigger_kind"
            )
        ]

    def __str__(self) -> str:
        return f"{self.job}: {self.kind}"


class TriggerEvent(models.Model):
    """One request a trigger received, and what SecondShift did with it.

    The waiting ones are the job's queue. The worker starts the oldest when the
    job is free, and the same row then says what became of the request.
    """

    class Outcome(models.TextChoices):
        WAITING = "waiting", "Waiting"
        STARTED = "started", "Started a run"
        # Not a run, by the job's own settings: a skipped or repeated event.
        IGNORED = "ignored", "Ignored"
        REFUSED = "refused", "Refused"
        # A newer request about the same thing took its place in the queue.
        SUPERSEDED = "superseded", "Superseded"

    trigger = models.ForeignKey(
        JobTrigger, on_delete=models.CASCADE, related_name="events"
    )
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    # Why it was ignored or refused, in words for the person who set it up.
    reason = models.CharField(max_length=500, blank=True)
    run = models.ForeignKey(
        Run,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trigger_events",
    )
    received_at = models.DateTimeField(auto_now_add=True)
    # The RunRequest, only while it waits. Each subject has one waiting request,
    # the newest.
    subject = models.CharField(max_length=100, blank=True, default="")
    repeat_key = models.CharField(max_length=100, blank=True, default="")
    occurred_at = models.DateTimeField(null=True, blank=True)
    body = models.BinaryField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["trigger", "subject"],
                condition=models.Q(outcome="waiting"),
                name="one_waiting_request_per_subject",
            )
        ]
        indexes = [
            models.Index(
                fields=["trigger", "received_at"], name="trigger_event_received_idx"
            )
        ]

    def __str__(self) -> str:
        return f"{self.trigger} at {self.received_at:%Y-%m-%d %H:%M}: {self.outcome}"


class ReviewStatus(models.Model):
    """The commit status GitHub shows for one job's review of one commit.

    Only review_statuses writes these. A row is dropped a while after its
    review ended.
    """

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="+")
    # GitHub keeps one status per commit and name, also when two pull requests
    # share the commit.
    commit_sha = models.CharField(max_length=64)
    # The name GitHub shows, kept so a change to it never leaves one pending.
    context = models.CharField(max_length=255)
    # What GitHub shows. Empty when that is not known, such as after a failed try.
    state = models.CharField(
        max_length=16,
        choices=[(item.value, item.value.title()) for item in CommitState],
        blank=True,
        default="",
    )
    description = models.CharField(max_length=140, blank=True, default="")
    url = models.URLField(max_length=500, blank=True, default="")
    # Tries that failed since the last one that worked, and when to try again.
    failures = models.PositiveSmallIntegerField(default=0)
    retry_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job", "commit_sha"], name="one_review_status_per_commit"
            )
        ]

    @property
    def posted(self) -> CommitStatus | None:
        if not self.state:
            return None
        return CommitStatus(CommitState(self.state), self.description, self.url)

    def __str__(self) -> str:
        return f"{self.job}: {self.commit_sha}"
