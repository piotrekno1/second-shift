"""Generate the private env files for a new container installation."""

import os
import posixpath
import re
import secrets
from pathlib import Path

import click
from cryptography.fernet import Fernet

from secondshift.config.constants import (
    ENVIRONMENT_VAR,
    SERVICE_VAR,
    AppEnv,
    Environment,
    SandboxRuntime,
    Service,
)
from secondshift.config.first_run import default_runner_images

ROLE_FILES = {role: f"{role}.env" for role in Service}
COMPOSE_FILE = "compose.env"
COMPOSE_EXAMPLE = "compose.env.example"


def prepare_directory(hostname: str, directory: Path) -> Path:
    if len(hostname) > 253 or not all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
        for label in hostname.split(".")
    ):
        raise ValueError(
            "Use a DNS hostname without a scheme, port, path or credentials"
        )
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    # Never overwrite existing configuration or replace its keys.
    if any((directory / name).exists() for name in [*ROLE_FILES.values(), ".env"]):
        raise FileExistsError(
            "Configuration already exists; reuse it rather than generating new keys"
        )
    return directory


def runner_values(token: str, allowed_host: str, directory: Path) -> dict[str, str]:
    runner = directory / "runner"
    runner.mkdir(mode=0o700, exist_ok=True)
    return {
        AppEnv.HTTP_BIND: "0.0.0.0:8002",
        AppEnv.HTTP_PROCESSES: "1",
        AppEnv.HTTP_TIMEOUT_SECONDS: "180",
        AppEnv.RUNNER_ALLOWED_HOSTS: allowed_host,
        AppEnv.RUNNER_SERVICE_TOKEN: token,
        AppEnv.RUNNER_RUNTIME: SandboxRuntime.GVISOR,
        AppEnv.DATA_DIR: str(runner),
        AppEnv.RUNNER_WORK_ROOT: str(runner),
    }


def write_private(path: Path, content: str) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        output.write(content)


def write_env(directory: Path, role: Service, values: dict[str, str]) -> None:
    lines = {ENVIRONMENT_VAR: Environment.PRODUCTION, SERVICE_VAR: role, **values}
    content = "".join(f"{name}={value}\n" for name, value in lines.items())
    if role == Service.RUNNER:
        content += "\n" + default_runner_images()
    write_private(directory / ROLE_FILES[role], content)


def compose_settings(
    storage: str | None, runner_root: str | None, sandbox_backend: str | None
) -> dict[str, str]:
    # The backup scripts read this path too, and compare it with the one Docker
    # reports, which has no "..", "//" or slash at the end.
    if runner_root is not None and not (
        re.fullmatch(r"/[A-Za-z0-9._-][A-Za-z0-9/._-]*", runner_root)
        and posixpath.normpath(runner_root) == runner_root
    ):
        raise ValueError(
            "Use a plain absolute path for the runner folder, with letters, "
            "digits, dots, dashes and underscores, and no '..', '//' or slash "
            "at the end"
        )
    chosen = {
        "ARTIFACT_STORAGE": storage,
        "RUNNER_ROOT": runner_root,
        "SANDBOX_BACKEND": sandbox_backend,
    }
    return {name: value for name, value in chosen.items() if value is not None}


def fill_compose_example(example: str, hostname: str, settings: dict[str, str]) -> str:
    """The example with this server's hostname, settings and new passwords."""
    remaining = dict(settings)
    lines = []
    for line in example.splitlines():
        name = line.partition("=")[0]
        if name in ("DOMAIN", "RUNNER_DOMAIN"):
            line = f"{name}={hostname.lower()}"
        elif re.fullmatch(r"[A-Z_]+_PASSWORD", name):
            line = f"{name}={secrets.token_hex(32)}"  # safe in a database URL
        elif name in remaining:
            line = f"{name}={remaining.pop(name)}"
        lines.append(line)
    if remaining:
        raise ValueError(f"This setup has no {', '.join(remaining)} setting")
    return "\n".join(lines) + "\n"


def compose_environment(
    hostname: str, directory: Path, settings: dict[str, str], runner: bool
) -> str | None:
    """What to write to compose.env, or None to leave it alone.

    Only a Compose folder has the example. An existing compose.env can hold the
    passwords of a running database, so it's never replaced.
    """
    example = directory / COMPOSE_EXAMPLE
    if example.exists():
        for_runner = any(
            line.startswith("RUNNER_DOMAIN=")
            for line in example.read_text().splitlines()
        )
        if for_runner != runner:
            raise ValueError(
                "This folder is for a runner on another host. Add --runner"
                if for_runner
                else "--runner is for the deploy/runner folder"
            )
    if not (directory / COMPOSE_FILE).exists() and example.exists():
        return fill_compose_example(example.read_text(), hostname, settings)
    if settings:
        raise ValueError(
            f"Can't set {', '.join(settings)}: there is a compose.env already, "
            f"or no {COMPOSE_EXAMPLE} to start from"
        )
    return None


def generate_runner_environment(hostname: str, directory: Path) -> None:
    """Only runner.env, for a runner on another host. The control plane
    registers it with the token in that file."""
    directory = prepare_directory(hostname, directory)
    token = secrets.token_urlsafe(48)
    write_env(
        directory, Service.RUNNER, runner_values(token, hostname.lower(), directory)
    )


def generate_environment(hostname: str, directory: Path) -> None:
    directory = prepare_directory(hostname, directory)
    common = {
        AppEnv.SECRET_KEY: secrets.token_urlsafe(48),
        AppEnv.ENCRYPTION_KEY: Fernet.generate_key().decode(),
        AppEnv.DATABASE_URL: "sqlite:////var/lib/secondshift/control.sqlite3",
    }
    public = {
        AppEnv.PUBLIC_URL: f"https://{hostname.lower()}",
    }
    token = secrets.token_urlsafe(48)
    configs = {
        Service.WEB: {
            **common,
            **public,
            AppEnv.RUNNER_SERVICE_URL: "http://secondshift-runner:8002",
            AppEnv.RUNNER_SERVICE_TOKEN: token,
            AppEnv.HTTP_TIMEOUT_SECONDS: "300",
        },
        Service.GATEWAY: {
            **common,
            # The agent broker runs workspace tools for subscription runs.
            AppEnv.RUNNER_SERVICE_URL: "http://secondshift-runner:8002",
            AppEnv.RUNNER_SERVICE_TOKEN: token,
            AppEnv.ALLOWED_HOSTS: "secondshift-gateway",
            AppEnv.HTTP_BIND: "0.0.0.0:8001",
            AppEnv.HTTP_GRACEFUL_TIMEOUT_SECONDS: "600",
        },
        Service.WORKER: {
            **common,
            **public,
            AppEnv.RUNNER_SERVICE_URL: "http://secondshift-runner:8002",
            AppEnv.RUNNER_SERVICE_TOKEN: token,
            AppEnv.MODEL_GATEWAY_URL: "http://secondshift-gateway:8001",
        },
        Service.RUNNER: runner_values(token, "secondshift-runner", directory),
    }
    for role, values in configs.items():
        write_env(directory, role, values)


@click.command(help=__doc__)
@click.option("--hostname", required=True, help="Public DNS hostname, without https://")
@click.option(
    "--directory",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path.cwd,
    show_default="current directory",
    help="Output directory.",
)
@click.option(
    "--runner",
    is_flag=True,
    help="Only runner.env, for a runner on another host. --hostname is its own.",
)
@click.option(
    "--storage",
    type=click.Choice(["s3", "filesystem"]),
    help="Where reports are stored, in a new compose.env.",
)
@click.option("--runner-root", help="The runner's folder, in a new compose.env.")
@click.option(
    "--sandbox-backend",
    type=click.Choice(["namespace", "e2b"]),
    help="Where sandboxes run without Docker, in a new compose.env.",
)
def main(
    hostname: str,
    directory: Path,
    runner: bool,
    storage: str | None,
    runner_root: str | None,
    sandbox_backend: str | None,
) -> None:
    generate = generate_runner_environment if runner else generate_environment
    try:
        directory = prepare_directory(hostname, directory)
        settings = compose_settings(storage, runner_root, sandbox_backend)
        # Fails before any file is written.
        compose = compose_environment(hostname, directory, settings, runner)
        generate(hostname, directory)
        if compose is not None:
            write_private(directory / COMPOSE_FILE, compose)
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from error
    if runner:
        click.echo("Created runner.env. Keep it private.")
    else:
        click.echo(
            "Created web.env, gateway.env, worker.env and runner.env. "
            "Keep these files private."
        )
    if compose is not None:
        click.echo("Created compose.env with new passwords. Keep it private too.")
        if "\nARTIFACT_STORAGE=s3\n" in compose:
            click.echo("Set your bucket in its ARTIFACT_ lines before you start.")


if __name__ == "__main__":
    main()
