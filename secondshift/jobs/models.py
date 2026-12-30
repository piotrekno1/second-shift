from django.core.exceptions import ValidationError
from django.db import models

from secondshift.connections.models import Connection
from secondshift.jobs.manifest import (
    ApprovedIssuesManifest,
    OpenIssuesManifest,
    WebhookManifest,
)
from secondshift.repositories.models import MANIFEST_FILE, Repository
from secondshift.workspaces.models import RunLimitOverrides, Workspace

# Why a job removed from the manifest cannot run or be resumed.
JOB_REMOVED = f"This job is no longer in {MANIFEST_FILE}. Add it back to run it."


class Job(RunLimitOverrides):
    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name="jobs",
    )
    repository = models.ForeignKey(
        Repository,
        on_delete=models.CASCADE,
        related_name="jobs",
    )
    key = models.SlugField(max_length=120)
    name = models.CharField(max_length=200)
    skill_path = models.CharField(max_length=500)
    # {"repository": "owner/name", "ref": <commit SHA>} when the skill is in
    # another public GitHub repository. skill_path is then a path there.
    skill_source = models.JSONField(null=True, blank=True)
    # The skill file at the synced commit, for people to read before a run.
    # Runs read the file from the commit, never from here.
    skill_text = models.TextField(blank=True, default="")
    skill_truncated = models.BooleanField(default=False)
    # Empty for a job that runs only when started manually.
    cron = models.CharField(max_length=100, blank=True, default="")
    timezone = models.CharField(max_length=64, default="UTC")
    # The schedule before a sync last changed it, and when, so the dashboard
    # can say what the change does to the month's spend.
    previous_cron = models.CharField(max_length=100, blank=True, default="")
    previous_timezone = models.CharField(max_length=64, blank=True, default="")
    schedule_changed_at = models.DateTimeField(null=True, blank=True)
    # How many of its own earlier reports each run starts with.
    history = models.PositiveSmallIntegerField(default=0)
    # Only triggers start runs side by side. A schedule or Run now needs the
    # job to be idle.
    max_parallel_runs = models.PositiveSmallIntegerField(default=1)
    # An Effort an owner chose for this job. Empty uses the model's setting.
    effort = models.CharField(max_length=16, blank=True, default="")
    # How many sub-agents one run may start.
    subagents = models.PositiveSmallIntegerField(default=0)
    # The sandbox environment the manifest names. Empty means the default.
    environment = models.CharField(max_length=40, blank=True, default="")
    # Commands that install dependencies before the agent starts.
    setup = models.JSONField(default=list, blank=True)
    # Trigger kinds the repository names, such as "webhook". See JobTrigger.
    triggers = models.JSONField(default=list, blank=True)
    # The repository's webhook settings: skip_when, repeat_key, repeat_window.
    webhook = models.JSONField(default=dict, blank=True)
    # The repository asks for a draft pull request with each run's changes.
    open_pull_request = models.BooleanField(default=False)
    # The repository asks to open the issues each run's agent proposes:
    # {"labels": [...], "max": n}. None when it does not.
    open_issues = models.JSONField(null=True, blank=True)
    # The issues a maintainer approved for the job: {"label": ...,
    # "hand_back": ...}. None when the job doesn't work on issues.
    approved_issues = models.JSONField(null=True, blank=True)
    # The repository asks to post each review on the pull request it is about.
    comment_on_pull_request = models.BooleanField(default=False)
    # Those reviews may also comment on the changed lines.
    comments_on_lines = models.BooleanField(default=False)
    # The skill that fixes a finding, or "default" for SecondShift's own
    # instructions. Empty when the job offers no fixes.
    fix_skill_path = models.CharField(max_length=500, blank=True, default="")
    # Off when someone paused the job, which stops its schedule and triggers.
    # Run now still works.
    enabled = models.BooleanField(default=True)
    next_run_at = models.DateTimeField(null=True, blank=True)
    # The latest scheduled time missed while the subscription had no usage left.
    # One run makes up for it, and for any before it, once usage is back.
    catch_up_for = models.DateTimeField(null=True, blank=True)
    # Set when a sync no longer finds the job in the manifest. The job and its
    # runs stay for history, but it cannot run until the manifest names it again,
    # which makes it active.
    removed_at = models.DateTimeField(null=True, blank=True)
    config_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta(RunLimitOverrides.Meta):
        constraints = [
            models.UniqueConstraint(
                fields=["repository", "key"],
                name="unique_repository_job_key",
            )
        ]
        ordering = ["repository__full_name", "name"]

    def __str__(self) -> str:
        return f"{self.repository}: {self.name}"

    @property
    def webhook_settings(self) -> WebhookManifest | None:
        return WebhookManifest.model_validate(self.webhook) if self.webhook else None

    @property
    def issue_settings(self) -> OpenIssuesManifest | None:
        if not self.open_issues:
            return None
        return OpenIssuesManifest.model_validate(self.open_issues)

    @property
    def approved_issue_settings(self) -> ApprovedIssuesManifest | None:
        if not self.approved_issues:
            return None
        return ApprovedIssuesManifest.model_validate(self.approved_issues)

    def capability_grant_status(self) -> str:
        """Summarize the required grants already loaded for this job."""
        requests = [
            request for request in self.capability_requests.all() if request.required
        ]
        statuses = [
            getattr(request, "grant", None).status
            if hasattr(request, "grant")
            else JobGrant.Status.PENDING
            for request in requests
        ]
        if JobGrant.Status.DENIED in statuses:
            return JobGrant.Status.DENIED
        if statuses and all(status == JobGrant.Status.APPROVED for status in statuses):
            return JobGrant.Status.APPROVED
        return JobGrant.Status.PENDING if requests else "not_required"


class CapabilityRequest(models.Model):
    class Kind(models.TextChoices):
        MCP = "mcp", "MCP"
        API = "api", "API"
        NOTIFICATION = "notification", "Notification"

    job = models.ForeignKey(
        Job,
        on_delete=models.CASCADE,
        related_name="capability_requests",
    )
    binding = models.SlugField(max_length=120)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    requested_tools = models.JSONField(default=list, blank=True)
    required = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job", "binding"],
                name="unique_job_capability_binding",
            )
        ]
        ordering = ["job", "binding"]

    def __str__(self) -> str:
        return f"{self.job}: {self.binding}"


class JobGrant(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        DENIED = "denied", "Denied"

    capability_request = models.OneToOneField(
        CapabilityRequest,
        on_delete=models.CASCADE,
        related_name="grant",
    )
    connection = models.ForeignKey(
        Connection,
        on_delete=models.PROTECT,
        related_name="job_grants",
        null=True,
        blank=True,
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    allowed_tools = models.JSONField(default=list, blank=True)
    # The owner's argument rules per approved tool. See jobs.tool_rules.
    tool_rules = models.JSONField(default=dict, blank=True)
    reviewed_by = models.ForeignKey(
        "auth.User",
        on_delete=models.PROTECT,
        related_name="reviewed_job_grants",
        null=True,
        blank=True,
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["capability_request__job", "capability_request__binding"]

    def __str__(self) -> str:
        return f"{self.capability_request}: {self.get_status_display()}"

    def clean(self) -> None:
        request = self.capability_request
        connection = self.connection
        if self.status == self.Status.APPROVED and connection is None:
            raise ValidationError("Approved grants require a connection.")
        if connection is None:
            return
        if request.job.workspace_id != connection.workspace_id:
            raise ValidationError("Grant and connection must belong to one workspace.")
        if request.kind != connection.kind:
            raise ValidationError(
                "Connection kind must match the requested capability."
            )
        if request.binding != connection.binding_key:
            raise ValidationError(
                "Connection binding must match the requested capability."
            )
        unknown_tools = set(self.allowed_tools) - set(request.requested_tools)
        if unknown_tools:
            raise ValidationError(
                {"allowed_tools": "Allowed tools must be requested by the job."}
            )
        if set(self.tool_rules) - set(self.allowed_tools):
            raise ValidationError(
                {"tool_rules": "Rules can only apply to approved tools."}
            )
