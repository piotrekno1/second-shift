from django.db import models


class RunnerSession(models.Model):
    class Status(models.TextChoices):
        STARTING = "starting", "Starting"
        ACTIVE = "active", "Active"
        STOPPED = "stopped", "Stopped"
        ERROR = "error", "Error"

    session_id = models.CharField(primary_key=True, max_length=80)
    run_id = models.PositiveBigIntegerField(db_index=True)
    repository = models.CharField(max_length=300)
    commit_sha = models.CharField(max_length=64)
    image = models.CharField(max_length=300)
    source_sha256 = models.CharField(max_length=64)
    collect_changes = models.BooleanField(default=False)
    history_sha256 = models.CharField(max_length=64, blank=True)
    skill_sha256 = models.CharField(max_length=64, blank=True)
    pull_request_sha256 = models.CharField(max_length=64, blank=True, default="")
    # The setup commands the spec names, run before the agent.
    setup = models.JSONField(default=list, blank=True)
    # Set when the agent's first command or run starts. Setup, which has
    # network access, never runs after that.
    setup_closed = models.BooleanField(default=False)
    # Whether the image has a timeout command. With it, a command that runs
    # too long ends inside the sandbox and the agent keeps its sandbox.
    command_timeout = models.BooleanField(default=False)
    container_name = models.CharField(max_length=120, unique=True)
    workspace_path = models.TextField()
    # The VM the session runs on, when sessions get one each.
    host_instance = models.CharField(max_length=64, blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.STARTING
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class RunnerCommand(models.Model):
    class Status(models.TextChoices):
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"

    session = models.ForeignKey(
        RunnerSession, on_delete=models.CASCADE, related_name="commands"
    )
    call_id = models.CharField(max_length=200)
    fingerprint = models.CharField(max_length=64)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.RUNNING
    )
    exit_code = models.IntegerField(null=True, blank=True)
    output = models.TextField(default="")
    timed_out = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("session", "call_id"), name="runner_unique_session_call"
            )
        ]


class AgentRelay(models.Model):
    """A running agent whose calls the runner relays. Removed when the agent
    ends, with its calls.
    """

    session = models.OneToOneField(
        RunnerSession, on_delete=models.CASCADE, related_name="+"
    )
    # SHA-256 of the broker token the agent sends. The token itself is kept
    # only in the agent's configuration.
    token_hash = models.CharField(max_length=64, unique=True)
    # The same for the model gateway token of a run on an API key.
    model_token_hash = models.CharField(
        max_length=64, unique=True, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)


class AgentCall(models.Model):
    """One call an agent sent, until the worker answers it."""

    id = models.UUIDField(primary_key=True)
    relay = models.ForeignKey(AgentRelay, on_delete=models.CASCADE, related_name="+")
    # The model API it is for. Empty for a tool call.
    model_path = models.CharField(max_length=100, blank=True, default="")
    headers = models.JSONField(default=dict, blank=True)
    body = models.BinaryField()
    # Set when the worker collects it. A tool call is handed out only once, so
    # a tool never runs twice for one call.
    collected = models.BooleanField(default=False)
    answer_status = models.PositiveSmallIntegerField(null=True, blank=True)
    answer_headers = models.JSONField(default=dict, blank=True)
    answer = models.BinaryField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
