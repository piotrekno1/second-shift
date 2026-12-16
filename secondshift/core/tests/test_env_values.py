"""Settings read from the environment stop the process on a wrong value."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from secondshift.config.constants import SandboxBackend
from secondshift.config.env_values import env_choice, env_int

NAME = "SECONDSHIFT_TEST_VALUE"


@pytest.mark.parametrize(
    ("value", "bounds", "message"),
    [
        ("0", {"minimum": 1}, "must be positive"),
        ("-1", {"minimum": 0}, "cannot be negative"),
        ("512", {"minimum": 1024}, "must be at least 1024"),
        ("9", {"minimum": 1, "maximum": 8}, "must be between 1 and 8"),
        ("9", {"maximum": 8}, "must be at most 8"),
        ("many", {}, "must be a whole number"),
    ],
)
def test_a_number_out_of_bounds_names_the_setting(
    monkeypatch: pytest.MonkeyPatch, value: str, bounds: dict[str, int], message: str
) -> None:
    monkeypatch.setenv(NAME, value)
    with pytest.raises(ImproperlyConfigured, match=f"^{NAME} {message}$"):
        env_int(NAME, default=5, **bounds)


def test_a_number_within_bounds_or_unset_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert env_int(NAME, default=5, minimum=1, maximum=8) == 5
    monkeypatch.setenv(NAME, "8")
    assert env_int(NAME, default=5, minimum=1, maximum=8) == 8


def test_a_choice_is_one_of_the_enum(monkeypatch: pytest.MonkeyPatch) -> None:
    assert (
        env_choice(NAME, SandboxBackend, default=SandboxBackend.DOCKER)
        is SandboxBackend.DOCKER
    )
    monkeypatch.setenv(NAME, "namespace")
    assert env_choice(NAME, SandboxBackend, default=SandboxBackend.DOCKER) is (
        SandboxBackend.NAMESPACE
    )
    monkeypatch.setenv(NAME, "kubernetes")
    with pytest.raises(ImproperlyConfigured, match="must be one of docker, namespace"):
        env_choice(NAME, SandboxBackend, default=SandboxBackend.DOCKER)
