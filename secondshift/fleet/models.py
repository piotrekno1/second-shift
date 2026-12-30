from django.db import models
from encrypted_model_fields.fields import EncryptedTextField


class Runner(models.Model):
    """One runner host the control plane can place runs on.

    The operator registers runners. Repository content never names one. The
    runner configured by SECONDSHIFT_RUNNER_SERVICE_URL is kept as the one
    named `default`.
    """

    class State(models.TextChoices):
        ACTIVE = "active", "Active"
        # Takes no new runs and finishes the ones it has.
        DRAINING = "draining", "Draining"
        DOWN = "down", "Down"

    name = models.SlugField(max_length=64, unique=True)
    url = models.URLField(max_length=500)
    # The runner's service token. Each runner may have its own.
    token = EncryptedTextField()
    # An operator label that groups runners for placement.
    pool = models.SlugField(max_length=64, default="default")
    # The most sessions it runs at once. Empty means no limit.
    max_sessions = models.PositiveIntegerField(null=True, blank=True)
    # The sandbox environments it offers, by name, as it last answered. Empty
    # until it first answers, which placement treats as offering any.
    environments = models.JSONField(null=True, blank=True)
    # The image behind each of those names, and the name jobs that set none
    # get. Shown on the settings page; placement reads only the names.
    images = models.JSONField(null=True, blank=True)
    default_environment = models.CharField(max_length=40, blank=True)
    # Whether it can run Claude Code and Codex, as it last answered. Empty
    # until it answers, or from a runner too old to say.
    agents = models.BooleanField(null=True, blank=True)
    # How it isolates sandboxes, as it last answered. Empty until it answers,
    # or from a runner too old to say.
    sandbox = models.CharField(max_length=32, blank=True)
    # Its version and commit, as it last answered. Empty until it answers, or
    # from a runner too old to say.
    build = models.CharField(max_length=64, blank=True, default="")
    # Its public provisioning key, pinned at first contact. Logins are sealed
    # only to it, so whoever answers in its place can't read them.
    provisioning_key = models.TextField(blank=True)
    # The operator's choice. Health is kept apart, so a runner that comes back
    # stays drained if the operator drained it.
    state = models.CharField(max_length=16, choices=State, default=State.ACTIVE)
    # When the worker's checks of it started failing. Empty while it answers.
    failing_since = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # The runs app made this table, so its migrations and content type stay
        # there and the move here needs no migration.
        app_label = "runs"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class LoginHome(models.Model):
    """The runner a subscription login's runs and checks go to.

    Codex refreshes its tokens into the runner's copy of the login, and the
    old refresh token stops working. Keeping each login on one runner keeps a
    single live copy, and that runner's lock lets one run use it at a time.
    A reconnect gives the login a new key, and so a new home.
    """

    credential_key = models.UUIDField(unique=True)
    runner = models.ForeignKey(Runner, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # The runs app made this table, so its migrations and content type stay
        # there and the move here needs no migration.
        app_label = "runs"

    def __str__(self) -> str:
        return f"{self.credential_key.hex} on {self.runner_id}"
