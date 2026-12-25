"""The settings page: what the server enforces.

Runner settings are server-owned (see AGENTS.md), so they are shown with the
environment variable that changes them rather than edited here. Run limits are
edited on the page within server maximums (see secondshift.workspaces.limits).
Nothing secret is included: no keys, connection URLs or filesystem paths.
"""

from dataclasses import dataclass
from enum import StrEnum

from django.conf import settings

from secondshift.config.constants import AppEnv, ArtifactStorage, Environment
from secondshift.config.formatting import duration_label
from secondshift.fleet.dao import runner_sandboxes
from secondshift.fleet.environments import runner_environments
from secondshift.runner_protocol.environments import (
    DEFAULT_SANDBOX,
    RunnerEnvironments,
    SandboxIsolation,
    environment_variable,
)

ISOLATION_LABELS = {
    SandboxIsolation.GVISOR: "Docker with gVisor",
    SandboxIsolation.DOCKER: "Docker without gVisor",
    SandboxIsolation.NAMESPACE: "Namespace VM per session",
    SandboxIsolation.E2B: "E2B VM per session",
}


class Tone(StrEnum):
    """Whether a value is a problem, so the page can mark it."""

    NONE = ""
    ATTENTION = "attention"
    DANGER = "danger"


@dataclass(frozen=True)
class SettingValue:
    label: str
    value: str
    env: str
    help: str
    tone: Tone = Tone.NONE


@dataclass(frozen=True)
class SettingGroup:
    title: str
    items: list[SettingValue]


def size_label(value: int) -> str:
    for unit, factor in (("MB", 1024 * 1024), ("KB", 1024)):
        if value >= factor and value % factor == 0:
            return f"{value // factor} {unit}"
    return f"{value:,} bytes"


def environment_label() -> str:
    return {Environment.DEV: "Development", Environment.LOCAL: "This computer"}.get(
        settings.ENVIRONMENT, "Production"
    )


def isolation_label(sandbox: str) -> str:
    """How one runner isolates sandboxes, in words."""
    if not sandbox:
        return "Not known yet"
    return ISOLATION_LABELS.get(sandbox, sandbox)


def sandbox_label() -> str:
    """How the runners isolate command sandboxes, in words."""
    reported = runner_sandboxes() - {""}
    if len(reported) > 1:
        return "Differs by runner"
    return isolation_label(reported.pop() if reported else "")


def image_label(image: str) -> str:
    """The image name with a short digest, e.g. python:3.13-slim @ 57b29a7c050c."""
    name, _, digest = image.partition("@sha256:")
    return f"{name} @ {digest[:12]}" if digest else image


def environment_items(runner_cards: bool = False) -> list[SettingValue]:
    """Which environment jobs get by default, then each one the runners offer.
    The runners own their images. When they all offer the same, the page
    shows it once. Otherwise it shows each runner's, or, when the page shows a
    card for each runner, leaves them to the cards.
    """
    offered = runner_environments()
    if not offered:
        return [
            SettingValue(
                "Environments",
                "No runner has answered",
                "",
                "Each runner lists its environments and images when the worker "
                "reaches it, once a minute.",
            )
        ]
    if all(item.environments == offered[0].environments for item in offered):
        return runner_environment_items(offered[0].environments, "")
    if runner_cards:
        return [
            SettingValue(
                "Environments",
                "Differ by runner",
                "",
                "Each runner above lists its environments and images.",
            )
        ]
    return [
        value
        for item in offered
        for value in runner_environment_items(item.environments, item.runner)
    ]


def runner_environment_items(
    environments: RunnerEnvironments, runner: str
) -> list[SettingValue]:
    """One runner's environments. Labels name the runner when it is given."""
    where = f" on {runner}" if runner else ""
    return [
        SettingValue(
            f"Default environment{where}",
            environments.default,
            DEFAULT_SANDBOX,
            "Jobs that set no environment run here.",
        ),
        *(
            SettingValue(
                f"Environment: {name}{where}",
                image_label(image),
                environment_variable(name),
                f"Jobs that set environment: {name} run on this image.",
            )
            for name, image in environments.images.items()
        ),
    ]


def repository_groups() -> list[SettingGroup]:
    """Background sync applies only to local repositories."""
    if not settings.LOCAL_REPOSITORIES_ENABLED:
        return []
    interval = settings.REPOSITORY_SYNC_INTERVAL_SECONDS
    return [
        SettingGroup(
            "Repositories",
            [
                SettingValue(
                    "Background sync",
                    f"Every {duration_label(interval)}" if interval > 0 else "Off",
                    AppEnv.REPOSITORY_SYNC_INTERVAL_SECONDS,
                    "New commits on a repository's branch apply on their own. "
                    "Each repository can turn this off.",
                ),
            ],
        )
    ]


def setting_groups(runner_cards: bool = False) -> list[SettingGroup]:
    """The server's settings, isolation first. With runner_cards, the page
    also shows a card for each runner."""
    retention = settings.RUN_RETENTION_DAYS
    return [
        sandbox_group(runner_cards),
        SettingGroup(
            "Runs",
            [
                SettingValue(
                    "History kept for",
                    f"{retention} days" if retention > 0 else "Forever",
                    AppEnv.RUN_RETENTION_DAYS,
                    "Finished runs and their files are deleted after this.",
                ),
                SettingValue(
                    "Step details on the timeline",
                    "Recorded" if settings.RECORD_STEP_DETAILS else "Off",
                    AppEnv.RECORD_STEP_DETAILS,
                    "Command lines, a failed command's output and a failed tool "
                    "call's error. Redacted and capped.",
                ),
                SettingValue(
                    "Largest stored output",
                    size_label(settings.RUN_OUTPUT_MAX_BYTES),
                    AppEnv.RUN_OUTPUT_MAX_BYTES,
                    "Longer reports keep their start and end.",
                ),
                SettingValue(
                    "File storage",
                    "Object storage (S3)"
                    if settings.ARTIFACT_STORAGE == ArtifactStorage.S3
                    else "Server filesystem",
                    AppEnv.ARTIFACT_STORAGE,
                    "Where run input and output files are kept.",
                ),
            ],
        ),
        *repository_groups(),
    ]


def sandbox_group(runner_cards: bool) -> SettingGroup:
    return SettingGroup(
        "Sandbox",
        [
            SettingValue(
                "Isolation",
                sandbox_label(),
                AppEnv.RUNNER_SANDBOX_BACKEND,
                "Each runner sets its own. A server runner on Docker refuses to "
                "start without gVisor.",
            ),
            SettingValue(
                "Network",
                "None",
                "",
                "Skills cannot reach the network. Model and approved MCP "
                "calls go through SecondShift.",
            ),
            *environment_items(runner_cards),
        ],
    )
