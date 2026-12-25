import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from secondshift.config import app
from secondshift.config.first_run import default_runner_images
from secondshift.config.settings.base import sqlalchemy_url

CHECKOUT_ENV = Path(__file__).resolve().parents[3] / ".env"

PRODUCTION_ENV = {
    "SECONDSHIFT_SECRET_KEY": "test-secret",
    "SECONDSHIFT_ENCRYPTION_KEY": "x2Ce3x8qg2ZDiZ0T3W2WXZkCw5rN0p8D2kMlcV1Wq3E=",
    "SECONDSHIFT_DATABASE_URL": "postgres://user:pass@db:5432/app",
    "SECONDSHIFT_CSRF_TRUSTED_ORIGINS": "https://app.example",
    "SECONDSHIFT_PUBLIC_URL": "https://app.example",
    "SECONDSHIFT_RUNNER_SERVICE_URL": "http://runner:8002",
    "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "runner-service-token-at-least-32-characters",
    "SECONDSHIFT_MODEL_GATEWAY_URL": "http://gateway:8001",
}


def load_settings(
    module: str, data_dir: Path, *, script: str = "", **variables: str
) -> subprocess.CompletedProcess[str]:
    # A fresh interpreter, so module-level settings code runs with only these
    # variables (the developer's .env must not mask a missing value).
    env = {
        key: value
        for key, value in os.environ.items()
        if key in {"PATH", "HOME", "SYSTEMROOT"}
    }
    # The checkout's .env is skipped, the data folder's is read as usual.
    script = (
        "import environ; read = environ.Env.read_env; "
        "environ.Env.read_env = staticmethod("
        f"lambda path, **k: None if str(path) == {str(CHECKOUT_ENV)!r} "
        "else read(path, **k)); "
        f"import {module} as s; "
        + (script or "print(s.DEBUG, s.SIGNUP_ENABLED, s.OUTBOUND_ALLOW_LOCAL)")
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        env={**env, "SECONDSHIFT_DATA_DIR": str(data_dir), **variables},
        capture_output=True,
        text=True,
        check=False,
    )


def test_production_reports_every_missing_value_at_once(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production", tmp_path, SECONDSHIFT_ENV="production"
    )

    assert result.returncode != 0
    for name in (
        "SECONDSHIFT_SECRET_KEY",
        "SECONDSHIFT_ENCRYPTION_KEY",
        "SECONDSHIFT_DATABASE_URL",
        "SECONDSHIFT_PUBLIC_URL",
    ):
        assert f"{name} must be" in result.stderr


def test_production_requires_an_https_frontend_url(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        **{**PRODUCTION_ENV, "SECONDSHIFT_PUBLIC_URL": "http://app.example"},
    )

    assert result.returncode != 0
    assert "SECONDSHIFT_PUBLIC_URL must be the public HTTPS address" in result.stderr


def test_production_loads_with_required_values_and_ignores_dev_flags(
    tmp_path: Path,
) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_OUTBOUND_ALLOW_LOCAL="true",
        **PRODUCTION_ENV,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["False", "False", "False"]


def test_cache_defaults_to_the_application_database(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        script="print(s.CACHES['default'])",
        **PRODUCTION_ENV,
    )

    assert result.returncode == 0, result.stderr
    assert "django.core.cache.backends.db.DatabaseCache" in result.stdout
    assert "secondshift_cache" in result.stdout


def test_cache_url_can_point_at_redis(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        script="print(s.CACHES['default']['BACKEND'])",
        **{**PRODUCTION_ENV, "SECONDSHIFT_CACHE_URL": "redis://cache:6379/0"},
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "django.core.cache.backends.redis.RedisCache"


@pytest.mark.parametrize("url", ["locmemcache://", "dummycache://"])
def test_production_refuses_a_cache_each_process_keeps_alone(
    tmp_path: Path, url: str
) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        **{**PRODUCTION_ENV, "SECONDSHIFT_CACHE_URL": url},
    )

    assert result.returncode != 0
    assert "SECONDSHIFT_CACHE_URL must be shared by every process" in result.stderr


def test_dev_defaults_apply_only_in_dev(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.dev", tmp_path, SECONDSHIFT_ENV="dev"
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["True", "True", "True"]


@pytest.mark.parametrize(
    ("module", "environment"),
    [
        ("secondshift.config.settings.dev", "production"),
        ("secondshift.config.settings.production", "dev"),
    ],
)
def test_settings_module_must_match_django_env(
    module: str, environment: str, tmp_path: Path
) -> None:
    result = load_settings(
        module, tmp_path, SECONDSHIFT_ENV=environment, **PRODUCTION_ENV
    )

    assert result.returncode != 0
    assert "requires SECONDSHIFT_ENV" in result.stderr


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgres://u:p@db/app", "postgresql+psycopg://u:p@db/app"),
        ("postgresql://u:p@db/app", "postgresql+psycopg://u:p@db/app"),
        ("sqlite:///db.sqlite3", "sqlite:///db.sqlite3"),
    ],
)
def test_dbos_url_names_the_psycopg_driver(url: str, expected: str) -> None:
    assert sqlalchemy_url(url) == expected


@pytest.mark.parametrize("environment", ["local", "dev"])
@pytest.mark.parametrize(
    "database_url",
    [None, "sqlite:////tmp/custom-secondshift.sqlite3", "postgres://u:p@db/app"],
)
def test_workflow_database_default(
    tmp_path: Path, environment: str, database_url: str | None
) -> None:
    variables = {"SECONDSHIFT_DATABASE_URL": database_url} if database_url else {}
    result = load_settings(
        f"secondshift.config.settings.{environment}",
        tmp_path,
        script="print(s.DBOS_SYSTEM_DATABASE_URL)",
        SECONDSHIFT_ENV=environment,
        **variables,
    )

    assert result.returncode == 0, result.stderr
    expected = (
        "postgresql+psycopg://u:p@db/app"
        if database_url and database_url.startswith("postgres:")
        else f"sqlite:///{tmp_path / 'workflows.sqlite3'}"
    )
    assert result.stdout.strip() == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("sqlite:////tmp/explicit.sqlite3", "sqlite:////tmp/explicit.sqlite3"),
        ("postgres://u:p@db/workflows", "postgresql+psycopg://u:p@db/workflows"),
    ],
)
def test_explicit_workflow_database_wins(
    tmp_path: Path, url: str, expected: str
) -> None:
    result = load_settings(
        "secondshift.config.settings.local",
        tmp_path,
        script="print(s.DBOS_SYSTEM_DATABASE_URL)",
        SECONDSHIFT_ENV="local",
        SECONDSHIFT_WORKFLOW_DATABASE_URL=url,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


KEYS_SCRIPT = (
    "print(s.SECRET_KEY); print(s.FIELD_ENCRYPTION_KEY); "
    "print(s.RUNNER_SERVICE_TOKEN); print(s.DATABASES['default']['NAME'])"
)


def test_dev_generates_keys_once_into_the_data_folder(tmp_path: Path) -> None:
    first = load_settings(
        "secondshift.config.settings.dev",
        tmp_path,
        script=KEYS_SCRIPT,
        SECONDSHIFT_ENV="dev",
    )
    second = load_settings(
        "secondshift.config.settings.dev",
        tmp_path,
        script=KEYS_SCRIPT,
        SECONDSHIFT_ENV="dev",
    )

    assert first.returncode == 0, first.stderr
    secret, field_key, runner_token, database = first.stdout.split()
    assert second.stdout == first.stdout
    assert len(secret) >= 50 and len(runner_token) >= 50
    Fernet(field_key.encode())
    assert database == str(tmp_path / "secondshift.sqlite3")
    # The runner's file holds its token and the sandbox images, never the
    # encryption key.
    runner_env = (tmp_path / "runner.env").read_text()
    assert runner_env == (
        f"SECONDSHIFT_RUNNER_SERVICE_TOKEN={runner_token}\n\n" + default_runner_images()
    )
    for name in (".env", "runner.env"):
        assert (tmp_path / name).stat().st_mode & 0o777 == 0o600


def test_configured_keys_win_over_the_data_folder(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.dev",
        tmp_path,
        script=KEYS_SCRIPT,
        SECONDSHIFT_ENV="dev",
        **PRODUCTION_ENV,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[:3] == [
        "test-secret",
        PRODUCTION_ENV["SECONDSHIFT_ENCRYPTION_KEY"],
        PRODUCTION_ENV["SECONDSHIFT_RUNNER_SERVICE_TOKEN"],
    ]


def test_production_never_generates_keys(tmp_path: Path) -> None:
    load_settings(
        "secondshift.config.settings.production", tmp_path, SECONDSHIFT_ENV="production"
    )

    assert list(tmp_path.iterdir()) == []


def test_debug_is_independent_in_dev_and_refused_in_production(
    tmp_path: Path,
) -> None:
    dev = load_settings(
        "secondshift.config.settings.dev",
        tmp_path,
        SECONDSHIFT_ENV="dev",
        SECONDSHIFT_DEBUG="false",
    )
    production = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_DEBUG="true",
        **PRODUCTION_ENV,
    )

    assert dev.returncode == 0, dev.stderr
    assert dev.stdout.split()[0] == "False"
    assert production.returncode != 0
    assert "SECONDSHIFT_DEBUG must be off" in production.stderr


@pytest.mark.parametrize(
    ("module", "database"),
    [
        ("secondshift.config.settings.dev", "SECONDSHIFT_DATABASE_URL"),
        ("secondshift.config.settings.runner", "SECONDSHIFT_RUNNER_DATABASE_URL"),
    ],
)
def test_sqlite_waits_for_writers_instead_of_failing(
    tmp_path: Path, module: str, database: str
) -> None:
    script = "print(s.DATABASES['default'].get('OPTIONS'))"
    runner = {
        "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "t" * 32,
        "SECONDSHIFT_SANDBOX_PYTHON": "python:3.13-slim",
        "SECONDSHIFT_SANDBOX_DEFAULT": "python",
    }
    sqlite = load_settings(
        module, tmp_path, script=script, SECONDSHIFT_ENV="dev", **runner
    )
    postgres = load_settings(
        module,
        tmp_path,
        script=script,
        SECONDSHIFT_ENV="dev",
        **{**runner, database: "postgres://user:pass@db:5432/app"},
    )

    assert "journal_mode=WAL" in sqlite.stdout
    assert "'transaction_mode': 'IMMEDIATE'" in sqlite.stdout
    assert postgres.stdout.strip() == "None"


def test_local_is_a_single_host_install_without_debug(tmp_path: Path) -> None:
    script = (
        "print(s.DEBUG, s.LOCAL_REPOSITORIES_ENABLED, s.OUTBOUND_ALLOW_LOCAL, "
        "s.STATIC_ROOT, s.RUNNER_SERVICE_URL, bool(s.FIELD_ENCRYPTION_KEY), "
        "s.FRONTEND_URL)"
    )
    result = load_settings(
        "secondshift.config.settings.local",
        tmp_path,
        script=script,
        SECONDSHIFT_ENV="local",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "False",
        "True",
        "True",
        "None",
        "http://127.0.0.1:8002",
        "True",
        "http://127.0.0.1:8000",
    ]
    assert (tmp_path / ".env").exists()


def test_gateway_service_serves_only_gateway_routes(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        script="print(s.ROOT_URLCONF, s.SECURE_SSL_REDIRECT)",
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="gateway",
        **PRODUCTION_ENV,
    )

    assert result.stdout.split() == ["secondshift.gateway.urls", "False"]


def test_runner_entry_point_ignores_other_settings_modules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "DJANGO_SETTINGS_MODULE", "secondshift.config.settings.production"
    )
    monkeypatch.setenv("SECONDSHIFT_SERVICE", "web")
    app.configure("runner")

    assert os.environ["DJANGO_SETTINGS_MODULE"] == "secondshift.config.settings.runner"


@pytest.mark.parametrize(
    ("module", "environment", "reads_checkout_env"),
    [
        ("secondshift.config.settings.local", "local", False),
        ("secondshift.config.settings.dev", "dev", True),
    ],
)
def test_local_ignores_the_checkout_env(
    module: str, environment: str, reads_checkout_env: bool, tmp_path: Path
) -> None:
    script = (
        "import environ; paths = []; "
        "environ.Env.read_env = staticmethod("
        "lambda path, **k: paths.append(str(path))); "
        f"import {module}; print({str(CHECKOUT_ENV)!r} in paths)"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "SECONDSHIFT_DATA_DIR": str(tmp_path),
            "SECONDSHIFT_ENV": environment,
        },
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(reads_checkout_env)


EMAIL_SCRIPT = "print(s.EMAIL_BACKEND.rsplit('.', 2)[-2], s.ACCOUNT_EMAIL_VERIFICATION)"


@pytest.mark.parametrize(
    ("module", "environment", "variables", "expected"),
    [
        ("production", "production", PRODUCTION_ENV, ["dummy", "none"]),
        ("local", "local", {}, ["console", "none"]),
        ("dev", "dev", {}, ["console", "optional"]),
        (
            "production",
            "production",
            {
                **PRODUCTION_ENV,
                "SECONDSHIFT_EMAIL_URL": "smtp://user:pw@mail.example:587",
            },
            ["smtp", "optional"],
        ),
    ],
)
def test_email_is_sent_and_confirmed_only_with_an_email_url(
    tmp_path: Path,
    module: str,
    environment: str,
    variables: dict[str, str],
    expected: list[str],
) -> None:
    result = load_settings(
        f"secondshift.config.settings.{module}",
        tmp_path,
        script=EMAIL_SCRIPT,
        SECONDSHIFT_ENV=environment,
        **variables,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == expected


def test_agent_defaults_exist_only_on_one_machine(tmp_path: Path) -> None:
    control = "print(s.AGENT_BROKER_URL, s.ALLOWED_HOSTS, sep='|')"
    runner = "print(s.AGENT_BROKER_URL)"
    token = {
        "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "t" * 40,
        "SECONDSHIFT_SANDBOX_PYTHON": "python:3.13-slim@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        "SECONDSHIFT_SANDBOX_DEFAULT": "python",
    }
    results = {
        "local": load_settings(
            "secondshift.config.settings.local",
            tmp_path / "local",
            script=control,
            SECONDSHIFT_ENV="local",
            SECONDSHIFT_MODEL_GATEWAY_URL="http://127.0.0.1:8201",
        ),
        "production": load_settings(
            "secondshift.config.settings.production",
            tmp_path / "production",
            script=control,
            SECONDSHIFT_ENV="production",
            **PRODUCTION_ENV,
        ),
        "local runner": load_settings(
            "secondshift.config.settings.runner",
            tmp_path / "local-runner",
            script=runner,
            SECONDSHIFT_ENV="local",
            SECONDSHIFT_MODEL_GATEWAY_URL="http://127.0.0.1:8201",
            **token,
        ),
        "dev runner": load_settings(
            "secondshift.config.settings.runner",
            tmp_path / "dev-runner",
            script=runner,
            SECONDSHIFT_ENV="dev",
            SECONDSHIFT_MODEL_GATEWAY_URL="http://127.0.0.1:8201",
            **token,
        ),
        "server runner": load_settings(
            "secondshift.config.settings.runner",
            tmp_path / "server-runner",
            script=runner,
            **token,
        ),
    }
    for result in results.values():
        assert result.returncode == 0, result.stderr
    output = {
        name: result.stdout.strip().split("|") for name, result in results.items()
    }

    broker = "http://host.docker.internal:8201/gateway/agent/mcp"
    assert output["local"] == [
        broker,
        "['localhost', '127.0.0.1', 'host.docker.internal']",
    ]
    # A server's Compose file sets the broker URL. Without it, agents are off.
    assert output["production"][0] == ""
    assert output["local runner"] == [broker]
    assert output["dev runner"] == [broker]
    assert output["server runner"] == [""]


@pytest.mark.parametrize(
    ("module", "service", "max_age"),
    [
        ("secondshift.config.settings.dev", "web", "60"),
        ("secondshift.config.settings.dev", "worker", "60"),
        ("secondshift.config.settings.dev", "gateway", "0"),
        ("secondshift.config.settings.runner", "runner", "0"),
    ],
)
def test_asgi_services_close_each_request_connection(
    module: str, service: str, max_age: str, tmp_path: Path
) -> None:
    # A connection kept by an ASGI request's thread is never closed. The
    # gateway once held more than 70 until Postgres refused new clients.
    result = load_settings(
        module,
        tmp_path,
        script="print(s.DATABASES['default']['CONN_MAX_AGE'])",
        SECONDSHIFT_ENV="dev",
        SECONDSHIFT_SERVICE=service,
        SECONDSHIFT_DB_CONN_MAX_AGE_SECONDS="60",
        SECONDSHIFT_RUNNER_SERVICE_TOKEN="r" * 40,
        SECONDSHIFT_SANDBOX_PYTHON="python:3.13-slim@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        SECONDSHIFT_SANDBOX_DEFAULT="python",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == max_age


@pytest.mark.parametrize(
    ("service", "database_url", "pool"),
    [
        (
            "gateway",
            "postgres://u:p@db:5432/app",
            "{'min_size': 2, 'max_size': 5, 'timeout': 10}",
        ),
        ("web", "postgres://u:p@db:5432/app", "None"),
        ("worker", "postgres://u:p@db:5432/app", "None"),
        ("gateway", "", "None"),
    ],
)
def test_asgi_services_reuse_postgres_connections_through_a_pool(
    service: str, database_url: str, pool: str, tmp_path: Path
) -> None:
    variables = {"SECONDSHIFT_DATABASE_URL": database_url} if database_url else {}
    result = load_settings(
        "secondshift.config.settings.dev",
        tmp_path,
        script="print(s.DATABASES['default'].get('OPTIONS', {}).get('pool'))",
        SECONDSHIFT_ENV="dev",
        SECONDSHIFT_SERVICE=service,
        SECONDSHIFT_DB_POOL_MAX_SIZE="5",
        **variables,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == pool
