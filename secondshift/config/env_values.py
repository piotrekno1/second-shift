"""Settings read from the environment and checked as they are read.

A wrong value stops the process at startup, with a message that names the
variable and says what it must be. The control plane's settings and the
runner's both use these, and import nothing else from each other.
"""

from enum import StrEnum

from django.core.exceptions import ImproperlyConfigured
from environ import Env

env = Env()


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
