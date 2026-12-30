"""What /-/health/, /-/status/ and `secondshift status` check.

/-/health/ is public, so its checks never show a build.
"""

import time
from typing import TypedDict

import httpx
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.cache import cache
from health_check.base import HealthCheck
from health_check.checks import Cache, Database
from health_check.exceptions import ServiceUnavailable

from secondshift.fleet.dao import all_runners
from secondshift.fleet.models import Runner
from secondshift.version import build

WORKER_REPORT_KEY = "worker-report"
# How often the worker reports. Its report also says whether the gateway answers.
WORKER_REPORT_SECONDS = 15
# Long enough that a restart or a slow task is not an outage.
WORKER_SILENT_SECONDS = 5 * 60
GATEWAY_TIMEOUT_SECONDS = 3


class WorkerReport(TypedDict):
    build: str
    gateway: bool
    at: float


def report_worker() -> None:
    """Record that the worker runs. Only the worker knows the gateway's address."""
    report = WorkerReport(build=build(), gateway=gateway_answers(), at=time.time())
    cache.set(WORKER_REPORT_KEY, report, timeout=None)


def gateway_answers() -> bool:
    url = f"{settings.MODEL_GATEWAY_URL.rstrip('/')}/-/health/"
    try:
        return httpx.get(
            url, timeout=GATEWAY_TIMEOUT_SECONDS, trust_env=False
        ).is_success
    except httpx.HTTPError:
        return False


async def recent_worker_report() -> WorkerReport:
    report: WorkerReport | None = await cache.aget(WORKER_REPORT_KEY)
    if report is None:
        raise ServiceUnavailable("The worker has not reported yet. Check its logs.")
    age = time.time() - report["at"]
    if age > WORKER_SILENT_SECONDS:
        raise ServiceUnavailable(
            f"The worker last reported {age // 60:.0f} minutes ago. Check its logs."
        )
    return report


class WorkerAlive(HealthCheck):
    async def run(self) -> None:
        await recent_worker_report()


class DetailedCheck(HealthCheck):
    """A check that also says what it found. For operators only."""

    detail = ""
    # Worth a look, but not a failure.
    warning = False

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.detail})"

    def describe(self, other_build: str) -> str:
        """Another service's build, with a warning when it isn't this one."""
        if other_build == build():
            return other_build
        self.warning = True
        if not other_build:
            return "version unknown"
        return f"{other_build}, differs from this server"


class Build(DetailedCheck):
    async def run(self) -> None:
        self.detail = build()


class Worker(DetailedCheck):
    async def run(self) -> None:
        report = await recent_worker_report()
        self.detail = self.describe(report["build"])


class Gateway(DetailedCheck):
    async def run(self) -> None:
        if not (await recent_worker_report())["gateway"]:
            raise ServiceUnavailable(
                "The gateway does not answer the worker. Check its logs."
            )


class Runners(DetailedCheck):
    async def run(self) -> None:
        runners = await sync_to_async(all_runners)()
        self.detail = (
            "; ".join(
                f"{runner.name} {self.describe(runner.build)}" for runner in runners
            )
            or "none registered"
        )
        silent = [
            runner.name
            for runner in runners
            if runner.state == Runner.State.ACTIVE and runner.failing_since
        ]
        if silent:
            raise ServiceUnavailable(f"Not answering: {', '.join(silent)}.")


HEALTH_CHECKS: list[type[HealthCheck]] = [Database, Cache, WorkerAlive]
STATUS_CHECKS: list[type[HealthCheck]] = [
    Build,
    Database,
    Cache,
    Worker,
    Gateway,
    Runners,
]
