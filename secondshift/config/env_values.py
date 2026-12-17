"""Settings read from the environment and checked as they are read.

A wrong value stops the process at startup, with a message that names the
variable and says what it must be. The control plane's settings and the
runner's both use these, and import nothing else from each other.
"""

import math
import re
from collections.abc import Iterable
from enum import StrEnum

from django.core.exceptions import ImproperlyConfigured
from environ import Env

env = Env()
# Docker's memory sizes, which count in powers of 1024: 2g, 512m, 2GiB or 2gb.
MEMORY = re.compile(r"(\d+(?:\.\d+)?) ?([kmgtp]?)i?b?", re.IGNORECASE)
MEMORY_UNITS = "kmgtp"
# Docker refuses a smaller memory limit.
MIN_MEMORY_BYTES = 6 * 1024**2


def env_int(
    name: str,
    *,
    default: int,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    """A whole number, within the bounds given."""
    try:
        value = env.int(name, default=default)
    except ValueError:
        raise ImproperlyConfigured(f"{name} must be a whole number") from None
    if (minimum is not None and value < minimum) or (
        maximum is not None and value > maximum
    ):
        raise ImproperlyConfigured(f"{name} {bounds(minimum, maximum)}")
    return value


def bounds(minimum: int | None, maximum: int | None) -> str:
    if minimum is not None and maximum is not None:
        return f"must be between {minimum} and {maximum}"
    if maximum is not None:
        return f"must be at most {maximum}"
    if minimum == 0:
        return "cannot be negative"
    if minimum == 1:
        return "must be positive"
    return f"must be at least {minimum}"


def env_choice[Choice: StrEnum](
    name: str, choices: type[Choice], *, default: Choice
) -> Choice:
    """One of an enum's values."""
    try:
        return choices(env.str(name, default=default))
    except ValueError:
        raise ImproperlyConfigured(
            f"{name} must be one of {', '.join(choices)}"
        ) from None


def env_secret(name: str, *, min_length: int) -> str:
    """A token or key, empty when unset. One that is set must be long enough.

    Whether it must be set depends on the process, so callers check that.
    """
    value = env.str(name, default="")
    if value and len(value) < min_length:
        raise ImproperlyConfigured(
            f"{name} must contain at least {min_length} characters"
        )
    return value


def env_match(name: str, *, default: str, pattern: str, what: str) -> str:
    """Text that matches a pattern in full, such as a region or a name.

    what says what the value must be, for the message.
    """
    value = env.str(name, default=default)
    if not re.fullmatch(pattern, value):
        raise ImproperlyConfigured(f"{name} must be {what}")
    return value


def env_cpus(name: str, *, default: str) -> float:
    """A number of CPUs, such as 2 or 0.5, as Docker's --cpus takes it."""
    try:
        cpus = float(env.str(name, default=default))
    except ValueError:
        cpus = math.nan
    if not math.isfinite(cpus) or cpus <= 0:
        raise ImproperlyConfigured(f"{name} must be a number of CPUs above 0")
    return cpus


def env_memory(name: str, *, default: str) -> int:
    """A memory size in Docker's format, such as 2g or 512m, in bytes."""
    found = MEMORY.fullmatch(env.str(name, default=default).strip())
    if found is None:
        raise ImproperlyConfigured(f"{name} must be a memory size, such as 2g")
    number, unit = found.groups()
    power = MEMORY_UNITS.index(unit.lower()) + 1 if unit else 0
    size = int(float(number) * 1024**power)
    if size < MIN_MEMORY_BYTES:
        raise ImproperlyConfigured(f"{name} must be at least 6m")
    return size


def refuse_problems(heading: str, problems: Iterable[tuple[bool, str]]) -> None:
    """Stop the process if any problem is true, listing every one at once."""
    if found := [message for problem, message in problems if problem]:
        raise ImproperlyConfigured(f"{heading}:\n- " + "\n- ".join(found))
