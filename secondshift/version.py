"""The release this process runs. Every part of SecondShift may import this."""

import os
from importlib.metadata import version


def build() -> str:
    """The version, with the commit when the image was built with one."""
    release = version("secondshift")
    revision = os.environ.get("SECONDSHIFT_REVISION", "")
    return f"{release} ({revision[:8]})" if revision else release
