from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import models

from secondshift.connections.models import Connection
from secondshift.workspaces.models import Workspace

# The repository file that lists jobs, at the repository root.
MANIFEST_FILE = ".secondshift.yaml"
SYNC_ERROR_MAX_CHARS = 500


class Repository(models.Model):
    class SourceType(models.TextChoices):
        GITHUB = "github", "GitHub"
        LOCAL = "local", "Local"

    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name="repositories",
    )
    source_type = models.CharField(
        max_length=16,
        choices=SourceType.choices,
        default=SourceType.GITHUB,
    )
    local_path = models.CharField(max_length=1000, blank=True)
    github_connection = models.ForeignKey(
        Connection,
        on_delete=models.PROTECT,
        related_name="repositories",
        null=True,
        blank=True,
    )
    external_id = models.CharField(max_length=64, blank=True)
    full_name = models.CharField(max_length=255)
    clone_url = models.URLField(blank=True)
    default_branch = models.CharField(max_length=255, default="main")
    enabled = models.BooleanField(default=False)
    # Sync new commits on the branch without pressing Resync.
    auto_sync = models.BooleanField(default=True)
    # Tasks may push a branch and open a draft pull request. Owners decide.
    allow_pull_requests = models.BooleanField(default=False)
    # Run CI on that branch at once. Off by default, because the patch is
    # untrusted until a person reviews it.
    pull_request_ci = models.BooleanField(default=False)
    # Jobs may open the issues their agent proposes. Owners decide.
    allow_issues = models.BooleanField(default=False)
    # Jobs may post their review on the pull request it is about. Owners decide.
    allow_pull_request_comments = models.BooleanField(default=False)
    config_path = models.CharField(max_length=255, default=MANIFEST_FILE)
    # The commit runs use. It moves only when a sync succeeds.
    config_sha = models.CharField(max_length=64, blank=True)
    # The newest commit a sync read, even if its configuration was invalid.
    checked_sha = models.CharField(max_length=64, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_sync_error = models.CharField(max_length=SYNC_ERROR_MAX_CHARS, blank=True)
    # The checked commit failed only because a linked skill could not be
    # fetched. Autosync tries it again, since no new commit will come.
    retry_sync = models.BooleanField(default=False)
    # When a sync was asked for. The worker runs it and clears this, so a
    # set value means a sync is waiting or running.
    sync_requested_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "full_name"],
                name="unique_workspace_repository",
            ),
            models.UniqueConstraint(
                fields=["workspace", "local_path"],
                condition=~models.Q(local_path=""),
                name="unique_workspace_local_repository",
            ),
        ]
        ordering = ["full_name"]
        verbose_name_plural = "repositories"

    def __str__(self) -> str:
        return self.display_name

    @property
    def accepts_runs(self) -> bool:
        return self.enabled and self.removed_at is None

    @property
    def is_github(self) -> bool:
        return self.source_type == self.SourceType.GITHUB

    @property
    def receives_pull_requests(self) -> bool:
        return self.is_github and self.allow_pull_requests

    @property
    def receives_issues(self) -> bool:
        return self.is_github and self.allow_issues

    @property
    def receives_pull_request_comments(self) -> bool:
        return self.is_github and self.allow_pull_request_comments

    @property
    def display_name(self) -> str:
        if self.source_type == self.SourceType.LOCAL and self.local_path:
            return Path(self.local_path).name
        return self.full_name

    def clean(self) -> None:
        if self.source_type == self.SourceType.LOCAL and not self.local_path:
            raise ValidationError(
                {"local_path": "Local repositories require a filesystem path."}
            )
        if self.source_type != self.SourceType.LOCAL and self.local_path:
            raise ValidationError(
                {"local_path": "Only local repositories may have a local path."}
            )
