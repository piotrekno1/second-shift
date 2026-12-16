import pytest

from secondshift.core import local_agents

IMAGE_ID = "sha256:" + "c" * 64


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
