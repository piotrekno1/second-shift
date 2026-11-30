from unittest.mock import Mock

import pytest

from secondshift.core import local_agents
from secondshift.docker import commands
from secondshift.docker.commands import DockerError

IMAGE_ID = "sha256:" + "c" * 64


@pytest.mark.parametrize(
    ("existing", "message"),
    [
        (None, "Preparing the agent image. The first start takes a few minutes."),
        (IMAGE_ID, "Checking the agent image."),
    ],
)
def test_up_builds_the_local_tag_but_leaves_a_chosen_image_alone(
    monkeypatch: pytest.MonkeyPatch, existing: str | None, message: str
) -> None:
    build = Mock(return_value=IMAGE_ID)
    monkeypatch.setattr(local_agents, "build_agent_image", build)
    monkeypatch.setattr(local_agents, "existing_image", Mock(return_value=existing))
    messages: list[str] = []

    local_agents.prepare_agent_image("secondshift-agent:local", messages.append)
    local_agents.prepare_agent_image("registry.example/agent@sha256:" + "d" * 64, print)
    local_agents.prepare_agent_image("", print)

    build.assert_called_once_with()
    assert messages == [message]


def test_failed_build_uses_the_last_image_or_explains(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failure = DockerError("docker build failed.", "step 1\nnetwork unreachable\n")
    monkeypatch.setattr(local_agents, "build_agent_image", Mock(side_effect=failure))
    monkeypatch.setattr(local_agents, "resolve_image_id", Mock(return_value=IMAGE_ID))
    messages: list[str] = []

    local_agents.prepare_agent_image("secondshift-agent:local", messages.append)
    assert "last one built" in messages[-1]

    monkeypatch.setattr(local_agents, "resolve_image_id", Mock(side_effect=failure))
    with pytest.raises(local_agents.AgentSetupError, match="network unreachable"):
        local_agents.prepare_agent_image("secondshift-agent:local", messages.append)


@pytest.mark.parametrize(
    ("platform", "owned", "expected"),
    [
        ("darwin", True, None),
        ("linux", False, None),
        ("linux", True, "172.17.0.1"),
    ],
)
def test_gateway_opens_to_the_bridge_only_when_this_host_owns_it(
    monkeypatch: pytest.MonkeyPatch, platform: str, owned: bool, expected: str | None
) -> None:
    # Docker Desktop under WSL2 reports "Docker Desktop (containerized)", and
    # Colima, OrbStack and Podman machines name themselves differently again.
    # Their bridge lives in a VM, so this host can't listen on it.
    run = Mock(return_value=Mock(returncode=0, stdout="0.0.0.0 172.17.0.1 fd00::1 "))
    monkeypatch.setattr(local_agents.sys, "platform", platform)
    monkeypatch.setattr(commands.subprocess, "run", run)
    monkeypatch.setattr(local_agents, "is_local_address", lambda address: owned)

    assert local_agents.container_gateway_host() == expected


def test_only_addresses_on_this_host_count_as_local() -> None:
    assert local_agents.is_local_address("127.0.0.1")
    # TEST-NET-1 is reserved for documentation and never assigned.
    assert not local_agents.is_local_address("192.0.2.1")


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        (None, ["127.0.0.1:8001"]),
        ("172.17.0.1", ["127.0.0.1:8001", "172.17.0.1:8001"]),
    ],
)
def test_the_dev_gateway_adds_only_the_bridge_address(
    monkeypatch: pytest.MonkeyPatch, host: str | None, expected: list[str]
) -> None:
    monkeypatch.setattr(local_agents, "container_gateway_host", lambda: host)
    assert local_agents.with_container_binds(["127.0.0.1:8001"]) == expected
