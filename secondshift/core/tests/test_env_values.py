"""Settings read from the environment stop the process on a wrong value."""

import pytest
from django.core.exceptions import ImproperlyConfigured

from secondshift.config.constants import SandboxBackend
from secondshift.config.env_values import (
    env_choice,
    env_cpus,
    env_int,
    env_match,
    env_memory,
    env_secret,
    refuse_problems,
)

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


def test_text_must_match_its_pattern_in_full(monkeypatch: pytest.MonkeyPatch) -> None:
    def read() -> str:
        return env_match(NAME, default="us", pattern=r"[a-z-]+", what="a region")

    assert read() == "us"
    monkeypatch.setenv(NAME, "eu-west")
    assert read() == "eu-west"
    monkeypatch.setenv(NAME, "eu/../west")
    with pytest.raises(ImproperlyConfigured, match=f"^{NAME} must be a region$"):
        read()


@pytest.mark.parametrize(
    ("value", "cpus"), [("2", 2.0), ("0.5", 0.5), (" 1.25 ", 1.25)]
)
def test_cpus_are_a_number_above_zero(
    monkeypatch: pytest.MonkeyPatch, value: str, cpus: float
) -> None:
    monkeypatch.setenv(NAME, value)
    assert env_cpus(NAME, default="2") == cpus


@pytest.mark.parametrize("value", ["0", "-1", "lots", "nan", "inf", "2 cpus"])
def test_anything_else_is_not_a_number_of_cpus(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(NAME, value)
    with pytest.raises(ImproperlyConfigured, match="must be a number of CPUs above 0"):
        env_cpus(NAME, default="2")


@pytest.mark.parametrize(
    ("value", "size"),
    [
        ("2g", 2 * 1024**3),
        ("512m", 512 * 1024**2),
        ("1536M", 1536 * 1024**2),
        # Docker takes these too, so a runner.env that works with it still does.
        ("2GiB", 2 * 1024**3),
        ("2gb", 2 * 1024**3),
        ("1.5g", 3 * 1024**3 // 2),
        ("1t", 1024**4),
        ("8388608", 8 * 1024**2),
    ],
)
def test_memory_is_read_in_dockers_format(
    monkeypatch: pytest.MonkeyPatch, value: str, size: int
) -> None:
    monkeypatch.setenv(NAME, value)
    assert env_memory(NAME, default="2g") == size


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("lots", "must be a memory size, such as 2g"),
        ("-1g", "must be a memory size, such as 2g"),
        ("2x", "must be a memory size, such as 2g"),
        ("1m", "must be at least 6m"),
    ],
)
def test_anything_else_is_not_a_memory_size(
    monkeypatch: pytest.MonkeyPatch, value: str, message: str
) -> None:
    monkeypatch.setenv(NAME, value)
    with pytest.raises(ImproperlyConfigured, match=f"^{NAME} {message}$"):
        env_memory(NAME, default="2g")


def test_every_problem_is_listed_at_once() -> None:
    refuse_problems("Fine", [(False, "not shown")])

    with pytest.raises(ImproperlyConfigured) as raised:
        refuse_problems(
            "Broken", [(True, "A is wrong"), (False, "no"), (True, "B too")]
        )

    assert str(raised.value) == "Broken:\n- A is wrong\n- B too"


def test_a_secret_that_is_set_must_be_long_enough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Unset is for the caller to refuse, where the process needs it.
    assert env_secret(NAME, min_length=32) == ""
    monkeypatch.setenv(NAME, "t" * 32)
    assert env_secret(NAME, min_length=32) == "t" * 32
    monkeypatch.setenv(NAME, "t" * 31)
    with pytest.raises(
        ImproperlyConfigured, match=f"^{NAME} must contain at least 32 characters$"
    ):
        env_secret(NAME, min_length=32)
