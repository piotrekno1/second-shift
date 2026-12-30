import uuid
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from encrypted_model_fields.fields import EncryptedTextField

from secondshift.github.app import AppCredentials
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.workspaces.models import Workspace

# Where a connection's metadata keeps its latest check. See checks.py.
LAST_CHECK_KEY = "last_check"


class Connection(models.Model):
    class Provider(models.TextChoices):
        GITHUB = "github", "GitHub"
        SENTRY = "sentry", "Sentry"
        MCP = "mcp", "MCP server"
        API = "api", "HTTP API"
        WEBHOOK = "webhook", "Webhook"
        ANTHROPIC = "anthropic", "Anthropic"
        OPENAI = "openai", "OpenAI"
        OPENROUTER = "openrouter", "OpenRouter"
        OPENAI_COMPATIBLE = "openai_compatible", "OpenAI-compatible"

    class Kind(models.TextChoices):
        SOURCE = "source", "Repository source"
        MCP = "mcp", "MCP"
        API = "api", "API"
        NOTIFICATION = "notification", "Notification"
        MODEL = "model", "Model provider"

    class AuthStrategy(models.TextChoices):
        OAUTH = "oauth", "OAuth"
        API_KEY = "api_key", "Encrypted API key"
        MANAGED = "managed", "Managed by service"
        NONE = "none", "None"

    class Status(models.TextChoices):
        CONNECTED = "connected", "Connected"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Disconnected"

    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name="connections",
    )
    provider = models.CharField(max_length=24, choices=Provider.choices)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    binding_key = models.SlugField(
        max_length=120,
        blank=True,
        help_text="Logical name used by repository manifests, for example observability.",
    )
    display_name = models.CharField(max_length=200)
    endpoint_url = models.URLField(blank=True)
    external_account_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.CONNECTED,
    )
    scopes = models.JSONField(default=list, blank=True)
    available_tools = models.JSONField(default=list, blank=True)
    # Model providers only. Runs may call just these models. Empty allows any.
    allowed_models = models.JSONField(default=list, blank=True)
    default_model = models.CharField(max_length=200, blank=True)
    # An Effort for that model. Empty means the model's own default.
    effort = models.CharField(max_length=16, blank=True, default="")
    # Model providers only: Claude Code or Codex, billed to this key. Empty for
    # SecondShift's built-in agent.
    agent = models.CharField(max_length=24, blank=True, default="")
    auth_strategy = models.CharField(
        max_length=24,
        choices=AuthStrategy.choices,
        default=AuthStrategy.OAUTH,
    )
    # Webhook URLs usually embed their own token, so they are stored encrypted
    # and only a redacted target label is ever returned.
    delivery_url = EncryptedTextField(blank=True, default="")
    access_token = EncryptedTextField(blank=True, default="")
    refresh_token = EncryptedTextField(blank=True, default="")
    expires_at = models.DateTimeField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    # Capability connections only. When off, a job that asks only for allowed
    # tools is approved without an owner, so merging the manifest is the review.
    require_approval = models.BooleanField(default=False)
    # GitHub sources only. Whether pull requests, issues and commits say
    # SecondShift made them. None keeps the default for the connection's kind.
    attribution = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["workspace", "provider", "external_account_id"],
                condition=~models.Q(external_account_id=""),
                name="unique_workspace_provider_account",
            ),
            models.UniqueConstraint(
                fields=["workspace", "binding_key"],
                condition=~models.Q(binding_key=""),
                name="unique_workspace_connection_binding",
            ),
        ]
        ordering = ["provider", "display_name"]

    def __str__(self) -> str:
        binding = f" [{self.binding_key}]" if self.binding_key else ""
        return f"{self.get_provider_display()}: {self.display_name}{binding}"

    @property
    def agent_backend(self) -> AgentBackend:
        """The agent that runs jobs on this model provider."""
        return AgentBackend(self.agent or AgentBackend.PYDANTIC)

    @property
    def tool_definitions(self) -> dict[str, Any]:
        """Each offered tool's definition, by provider tool name."""
        return self.metadata.get("tools") or {}

    @property
    def settings(self) -> dict[str, str]:
        """Owner-chosen settings, such as an MCP scope. Never a credential."""
        return dict(self.metadata.get("settings", {}))

    @property
    def offered_tools(self) -> dict[str, Any]:
        """Every tool the server offers, when the owner chooses among them."""
        return self.metadata.get("offered_tools") or {}

    @property
    def last_check(self) -> dict[str, Any] | None:
        """The latest check or delivery result. See checks.record_check."""
        return self.metadata.get(LAST_CHECK_KEY)

    @property
    def failed_last_check(self) -> bool:
        return (self.last_check or {}).get("ok") is False

    @property
    def token_expired(self) -> bool:
        """The saved token is past its expiry. It is never sent."""
        return bool(self.expires_at and self.expires_at <= timezone.now())

    @property
    def current_status(self) -> str:
        """The saved status, or expired once a token that cannot refresh runs out.

        An OAuth token past its expiry still counts as connected. It refreshes
        when used, and a refused refresh saves the expired status.
        """
        if (
            self.status == self.Status.CONNECTED
            and self.auth_strategy != self.AuthStrategy.OAUTH
            and self.token_expired
        ):
            return self.Status.EXPIRED
        return self.status

    @property
    def is_connected(self) -> bool:
        return self.current_status == self.Status.CONNECTED

    def clean(self) -> None:
        # Repositories never name model providers, so they need no binding.
        if self.kind != self.Kind.MODEL and not self.binding_key:
            raise ValidationError(
                {"binding_key": "Capability connections require a logical binding."}
            )


class OAuthAuthorization(models.Model):
    """One browser sign-in in progress. Single use, and short-lived."""

    workspace = models.ForeignKey(
        Workspace,
        on_delete=models.CASCADE,
        related_name="oauth_authorizations",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="oauth_authorizations",
    )
    # Set when reconnecting an existing connection.
    connection = models.ForeignKey(
        Connection,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="oauth_authorizations",
    )
    state = models.CharField(max_length=64, unique=True)
    code_verifier = EncryptedTextField()
    provider = models.CharField(max_length=24, choices=Connection.Provider.choices)
    binding_key = models.SlugField(max_length=120, blank=True)
    display_name = models.CharField(max_length=200, blank=True)
    connection_settings = models.JSONField(default=dict, blank=True)
    scopes = models.JSONField(default=list, blank=True)
    # The new connection's setting. A reconnect keeps the connection's own.
    require_approval = models.BooleanField(default=False)
    # Issuer, token endpoint, client ID, and resource. None of these are secret.
    oauth = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"OAuth sign-in for {self.binding_key or self.provider}"


class AgentConnection(models.Model):
    """A person's agent login. Authentication is never part of a run plan."""

    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    backend = models.CharField(max_length=24)
    display_name = models.CharField(max_length=200)
    auth_data = EncryptedTextField()
    credential_key = models.UUIDField(default=uuid.uuid4, editable=False)
    connected = models.BooleanField(default=True)
    # Empty means no cap. Runs past it in a rolling 24 hours are refused.
    max_runs_per_day = models.PositiveIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)]
    )
    # The model the CLI runs, as the owner wrote it. Empty means its default.
    default_model = models.CharField(max_length=200, blank=True)
    # An Effort for that model. Empty means the model's own default.
    effort = models.CharField(max_length=16, blank=True, default="")
    # The last login check: ok, reason, message and checked_at. Never CLI output.
    last_check = models.JSONField(null=True, blank=True)
    # When the check running now started. Empty when none runs.
    check_started_at = models.DateTimeField(null=True, blank=True)
    # When the plan's usage ran out, and when runs may use it again. Both are
    # cleared once the login works, so an old pause that ended still shows here.
    usage_ran_out_at = models.DateTimeField(null=True, blank=True)
    usage_paused_until = models.DateTimeField(null=True, blank=True)
    # The provider gave the time above. Otherwise it is only when to try again.
    usage_reset_known = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class AgentCredentialCleanup(models.Model):
    """Cached copies of a login that runners still have to remove.

    The row is saved with the disconnect or reconnect that replaced the login.
    Any runner may hold a copy, so every registered runner is asked. The row is
    deleted once each one confirms its copy is gone. The worker retries the
    rows that remain.
    """

    credential_key = models.UUIDField(unique=True)
    # Empty once the login itself is gone. The copy is still removed.
    connection = models.ForeignKey(
        AgentConnection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="credential_cleanups",
    )
    # The names of the runners that confirmed their copy is gone.
    removed_from = models.JSONField(default=list, blank=True)
    attempts = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Runner cleanup for {self.credential_key.hex}"


class GitHubApp(models.Model):
    """The GitHub App created in the dashboard. It serves the whole server.

    The SECONDSHIFT_GITHUB_APP_* settings win over it.
    """

    # Every row takes this ID, so there is never a second one.
    ONLY_ID = 1

    app_id = models.CharField(max_length=40)
    slug = models.CharField(max_length=200)
    client_id = models.CharField(max_length=200)
    client_secret = EncryptedTextField()
    private_key = EncryptedTextField()
    # Empty when the App was created without a webhook.
    webhook_secret = EncryptedTextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "GitHub App"

    def __str__(self) -> str:
        return self.slug

    @property
    def credentials(self) -> AppCredentials:
        return AppCredentials(
            app_id=self.app_id,
            slug=self.slug,
            client_id=self.client_id,
            client_secret=self.client_secret,
            private_key=self.private_key,
            webhook_secret=self.webhook_secret,
        )
