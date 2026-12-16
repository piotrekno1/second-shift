"""Settings for the separately deployed command runner.

This module deliberately does not import the control-plane settings. The runner
has its own apps, database credentials, authentication token, and network policy.
"""

import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured
from environ import Env

from secondshift.config.constants import (
    ENVIRONMENT_VAR,
    LOCAL_GATEWAY_URL,
    AppEnv,
    Environment,
    SandboxBackend,
    SandboxRuntime,
    Service,
    default_agent_image,
)
from secondshift.config.logging import logging_config
from secondshift.runner_protocol.agents import local_agent_broker_url
from secondshift.runner_protocol.environments import (
    EnvironmentConfigError,
    configured_environments,
)
from secondshift.runner_protocol.sessions import MAX_SETUP_SECONDS

env = Env()
# On a single host the runner shares the data folder, but reads only runner.env
# (its token), never the control plane's .env with the encryption key.
DATA_DIR = Path(env.str(AppEnv.DATA_DIR, default="~/.secondshift")).expanduser()
Env.read_env(DATA_DIR / "runner.env")

# Nothing in the runner signs data (no sessions, no auth cookies), so a
# per-process key is enough and there is nothing to configure.
SECRET_KEY = secrets.token_urlsafe(50)
DEBUG = False
ALLOWED_HOSTS = env.list(
    AppEnv.RUNNER_ALLOWED_HOSTS, default=["127.0.0.1", "localhost"]
)

INSTALLED_APPS = ["django.contrib.contenttypes", "secondshift.runner"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware"]
ROOT_URLCONF = "secondshift.runner.urls"

USE_TZ = True
TIME_ZONE = "UTC"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024

RUNNER_WORK_ROOT = Path(
    env.str(AppEnv.RUNNER_WORK_ROOT, default=str(DATA_DIR / "runner"))
).resolve()
RUNNER_WORK_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
RUNNER_DATABASE_URL = env.str(
    "SECONDSHIFT_RUNNER_DATABASE_URL",
    default=f"sqlite:///{RUNNER_WORK_ROOT / 'runner.sqlite3'}",
)
DATABASES = {
    "default": {
        **env.db_url_config(RUNNER_DATABASE_URL),
        # The runner is served over ASGI, where each request's database work
        # runs on its own thread. A connection kept past the request is never
        # used or closed again.
        "CONN_MAX_AGE": 0,
        "CONN_HEALTH_CHECKS": True,
    }
}

# One person's machine: dev or local mode, not a server.
SINGLE_HOST = os.environ.get(ENVIRONMENT_VAR) in {Environment.DEV, Environment.LOCAL}
RUNNER_SERVICE_TOKEN = env.str(AppEnv.RUNNER_SERVICE_TOKEN, default="")
# Sandbox images come only from the runner's env. Generated runner.env files
# start with the ones in secondshift/config/runner_images.env.
if os.environ.get("SECONDSHIFT_RUNNER_IMAGE"):
    raise ImproperlyConfigured(
        "SECONDSHIFT_RUNNER_IMAGE is replaced. Name its image "
        "SECONDSHIFT_SANDBOX_<NAME>, such as SECONDSHIFT_SANDBOX_PYTHON, and set "
        "SECONDSHIFT_SANDBOX_DEFAULT to that name."
    )
# A server requires each image pinned by digest. Only one machine may use tags.
try:
    RUNNER_ENVIRONMENTS = configured_environments(
        os.environ, require_digest=not SINGLE_HOST
    )
except EnvironmentConfigError as error:
    raise ImproperlyConfigured(
        f"{error} secondshift/config/runner_images.env has the default sandboxes."
    ) from error
# Where sandboxes run: this runner's Docker, or a fresh Namespace VM for each
# session. Only the operator chooses.
RUNNER_SANDBOX_BACKEND = env.str(
    AppEnv.RUNNER_SANDBOX_BACKEND, default=SandboxBackend.DOCKER
)
# The Docker backend's runtime. The Namespace backend ignores it.
RUNNER_RUNTIME = env.str(AppEnv.RUNNER_RUNTIME, default=SandboxRuntime.GVISOR)
RUNNER_NAMESPACE_TOKEN = env.str("SECONDSHIFT_RUNNER_NAMESPACE_TOKEN", default="")
RUNNER_NAMESPACE_REGION = env.str("SECONDSHIFT_RUNNER_NAMESPACE_REGION", default="us")
RUNNER_NAMESPACE_CPUS = env.int("SECONDSHIFT_RUNNER_NAMESPACE_CPUS", default=2)
RUNNER_NAMESPACE_MEMORY_MB = env.int(
    "SECONDSHIFT_RUNNER_NAMESPACE_MEMORY_MB", default=4096
)
# A VM is deleted at this deadline even if the runner never ends its session.
# Longer than the longest run SecondShift allows, two hours.
RUNNER_NAMESPACE_SESSION_MINUTES = env.int(
    "SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES", default=150
)
# Long enough for a project's full checks on the sandbox's 2 CPUs.
RUNNER_COMMAND_TIMEOUT_SECONDS = env.int(
    "SECONDSHIFT_RUNNER_COMMAND_TIMEOUT_SECONDS", default=300
)
RUNNER_COMMAND_OUTPUT_MAX_BYTES = env.int(
    "SECONDSHIFT_RUNNER_COMMAND_OUTPUT_MAX_BYTES", default=1024 * 1024
)
RUNNER_MEMORY = env.str("SECONDSHIFT_RUNNER_MEMORY", default="2g")
RUNNER_CPUS = env.str("SECONDSHIFT_RUNNER_CPUS", default="2")
# Threads count too. SecondShift's own tests peak at about 520, and Node
# starts a thread pool per process.
RUNNER_PIDS_LIMIT = env.int("SECONDSHIFT_RUNNER_PIDS_LIMIT", default=1024)
# A runner started as root still runs sandboxes as an unprivileged user.
UNPRIVILEGED_ID = 10001
RUNNER_SANDBOX_UID = env.int(
    "SECONDSHIFT_RUNNER_SANDBOX_UID", default=os.getuid() or UNPRIVILEGED_ID
)
RUNNER_SANDBOX_GID = env.int(
    "SECONDSHIFT_RUNNER_SANDBOX_GID", default=os.getgid() or UNPRIVILEGED_ID
)

if len(RUNNER_SERVICE_TOKEN) < 32:
    raise ImproperlyConfigured(
        "SECONDSHIFT_RUNNER_SERVICE_TOKEN must contain at least 32 characters. "
        "On a single host, start SecondShift once to generate it in runner.env."
    )
if RUNNER_SANDBOX_BACKEND not in set(SandboxBackend):
    raise ImproperlyConfigured(
        f"SECONDSHIFT_RUNNER_SANDBOX_BACKEND must be one of {', '.join(SandboxBackend)}"
    )
if RUNNER_SANDBOX_BACKEND == SandboxBackend.DOCKER:
    if RUNNER_RUNTIME not in set(SandboxRuntime):
        raise ImproperlyConfigured(
            f"SECONDSHIFT_RUNNER_RUNTIME must be one of {', '.join(SandboxRuntime)}"
        )
    # Plain Docker is for one person's machine. A server runs gVisor.
    if not SINGLE_HOST and RUNNER_RUNTIME != SandboxRuntime.GVISOR:
        raise ImproperlyConfigured(
            "SECONDSHIFT_RUNNER_RUNTIME must be runsc (gVisor) on a server"
        )
if RUNNER_SANDBOX_BACKEND == SandboxBackend.NAMESPACE:
    if not RUNNER_NAMESPACE_TOKEN:
        raise ImproperlyConfigured(
            "SECONDSHIFT_RUNNER_NAMESPACE_TOKEN must be set to run sandboxes on Namespace"
        )
    if not re.fullmatch(r"[a-z0-9-]+", RUNNER_NAMESPACE_REGION):
        raise ImproperlyConfigured("SECONDSHIFT_RUNNER_NAMESPACE_REGION is invalid")
    if RUNNER_NAMESPACE_CPUS < 1 or RUNNER_NAMESPACE_MEMORY_MB % 1024:
        raise ImproperlyConfigured(
            "A Namespace VM needs at least one CPU and memory in whole GiB"
        )
    if RUNNER_NAMESPACE_SESSION_MINUTES < 1:
        raise ImproperlyConfigured(
            "SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES must be positive"
        )
if RUNNER_COMMAND_TIMEOUT_SECONDS < 1:
    raise ImproperlyConfigured("Runner command timeout must be positive")
if RUNNER_COMMAND_OUTPUT_MAX_BYTES < 1024:
    raise ImproperlyConfigured("Runner output limit must be at least 1024 bytes")
if RUNNER_PIDS_LIMIT < 1:
    raise ImproperlyConfigured("Runner PID limit must be positive")
if RUNNER_SANDBOX_UID < 0 or RUNNER_SANDBOX_GID < 0:
    raise ImproperlyConfigured("Runner sandbox UID and GID cannot be negative")
# Each workspace is chowned to the sandbox user. Without root that only works
# for the runner's own user and groups, so fail at startup, not on the first run.
if os.geteuid() != 0 and (
    os.geteuid() != RUNNER_SANDBOX_UID
    or RUNNER_SANDBOX_GID not in {os.getegid(), *os.getgroups()}
):
    raise ImproperlyConfigured(
        "SECONDSHIFT_RUNNER_SANDBOX_UID/GID name another user, which needs a "
        "runner running as root. Unset them to use the runner's own user."
    )

LOGGING = logging_config(
    env.str(AppEnv.LOG_LEVEL, default="INFO").upper(), Service.RUNNER
)


# CLI agent execution. Servers turn it on by setting an image pinned by digest.
# On one person's machine, `secondshift up` or process-compose builds a tag.
# Only there may the runner resolve a tag, once per run.
AGENT_IMAGE = env.str(
    AppEnv.AGENT_IMAGE, default=default_agent_image(os.environ.get(ENVIRONMENT_VAR))
)
# An internal Docker network with no route out. The runner refuses any other.
AGENT_NETWORK = env.str(AppEnv.AGENT_NETWORK, default="secondshift-agents")
AGENT_IMAGE_TAGS_ALLOWED = SINGLE_HOST
AGENT_BROKER_URL = env.str(
    AppEnv.AGENT_BROKER_URL,
    default=local_agent_broker_url(
        env.str(AppEnv.MODEL_GATEWAY_URL, default=LOCAL_GATEWAY_URL)
    )
    if SINGLE_HOST
    else "",
)

# When set, this runner's agents send their tool calls to the runner on this
# port, and the worker collects them. For a runner on another host, which
# can't reach the gateway. The agent broker URL then names the egress proxy's
# forward to this port.
AGENT_RELAY_PORT = env.int(AppEnv.RUNNER_AGENT_RELAY_PORT, default=0)
if AGENT_RELAY_PORT and (relay_host := urlsplit(AGENT_BROKER_URL).hostname):
    ALLOWED_HOSTS = [*ALLOWED_HOSTS, relay_host]

AGENT_AUTH_ROOT = RUNNER_WORK_ROOT / "agent-auth"
# Agents reach their provider only through the egress proxy. A server runs it
# as its own service at this address on the agent network. On one machine the
# runner starts it itself, with no address set.
AGENT_PROXY_ADDRESS = env.str("SECONDSHIFT_AGENT_PROXY_ADDRESS", default="")
AGENT_MANAGED_PROXY = SINGLE_HOST and not AGENT_PROXY_ADDRESS

# Setup commands install a job's dependencies before the agent starts. They
# run on their own internal network, whose only way out is a proxy that allows
# package registries. A server turns setup on by running that proxy at this
# address. On one machine the runner starts it itself.
RUNNER_SETUP_NETWORK = env.str(
    "SECONDSHIFT_RUNNER_SETUP_NETWORK", default="secondshift-setup"
)
RUNNER_SETUP_PROXY_ADDRESS = env.str(
    "SECONDSHIFT_RUNNER_SETUP_PROXY_ADDRESS", default=""
)
RUNNER_SETUP_MANAGED_PROXY = SINGLE_HOST and not RUNNER_SETUP_PROXY_ADDRESS
RUNNER_SETUP_TIMEOUT_SECONDS = env.int(
    "SECONDSHIFT_RUNNER_SETUP_TIMEOUT_SECONDS", default=600
)
if not 1 <= RUNNER_SETUP_TIMEOUT_SECONDS <= MAX_SETUP_SECONDS:
    raise ImproperlyConfigured(
        "SECONDSHIFT_RUNNER_SETUP_TIMEOUT_SECONDS must be between 1 and "
        f"{MAX_SETUP_SECONDS}."
    )

if AGENT_IMAGE:
    DATA_UPLOAD_MAX_MEMORY_SIZE = 512 * 1024
