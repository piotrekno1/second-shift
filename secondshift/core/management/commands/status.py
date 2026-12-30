"""Show what runs here and whether it works."""

import asyncio
import json
import logging
import os

import djclick as click
from django.conf import settings
from health_check.base import HealthCheckResult

from secondshift.config.constants import Environment
from secondshift.core import launcher, local_output, terminal
from secondshift.core.health import STATUS_CHECKS

COLORS = {"ok": "green", "warn": "yellow", "fail": "red"}


@click.command()
@click.option("--json", "as_json", is_flag=True, help="Print the checks as JSON.")
def command(as_json: bool) -> None:
    """Show each service's health.

    On a server, also show what is deployed, and exit 1 when something is down.
    """
    if settings.ENVIRONMENT == Environment.LOCAL and not as_json:
        local_status()
    else:
        server_status(as_json)


def server_status(as_json: bool) -> None:
    """Run the checks behind /-/status/ in this process."""
    # The package logs each failed check with a traceback. The output says it.
    logging.getLogger("health_check").setLevel(logging.ERROR)
    checks = {
        type(result.check).__name__.lower(): describe(result)
        for result in asyncio.run(run_checks())
    }
    if as_json:
        click.echo(json.dumps(checks, indent=2))
    else:
        for name, check in checks.items():
            status = click.style(f"{check['status']:<4}", fg=COLORS[check["status"]])
            click.echo(f"{status}  {name:<8}  {check['detail']}".rstrip())
    if any(check["status"] == "fail" for check in checks.values()):
        raise SystemExit(1)


async def run_checks() -> list[HealthCheckResult]:
    return await asyncio.gather(*(check().get_result() for check in STATUS_CHECKS))


def describe(result: HealthCheckResult) -> dict[str, str]:
    detail = getattr(result.check, "detail", "")
    if result.error:
        return {"status": "fail", "detail": f"{result.error.message} {detail}".strip()}
    warning = getattr(result.check, "warning", False)
    return {"status": "warn" if warning else "ok", "detail": detail}


def local_status() -> None:
    """Inspect the local supervisor without starting services."""
    if not local_output.is_running():
        click.echo("SecondShift is stopped. Start it with secondshift up.")
        return
    state = local_output.load_state()
    if state is None:
        click.echo("SecondShift is starting.")
        return
    click.echo(f"Dashboard: {terminal.link(state['url'])}")
    all_ready = True
    for name, service in state["services"].items():
        ready = is_alive(service["pid"]) and launcher.is_ready(
            name, service["health_url"]
        )
        all_ready &= ready
        label = (
            click.style("ready", fg="green")
            if ready
            else click.style("starting or unavailable", fg="yellow")
        )
        click.echo(f"  {name}: {label}")
    if not all_ready:
        terminal.note(local_output.LOGS_HINT)
        raise SystemExit(1)


def is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # The process exists but belongs to another user.
        return True
    return True
