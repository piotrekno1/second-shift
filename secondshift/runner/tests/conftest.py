from typing import Any

import pytest

from secondshift.config.constants import SandboxRuntime


@pytest.fixture(autouse=True)
def use_production_runner_runtime(settings: Any) -> None:
    settings.RUNNER_RUNTIME = SandboxRuntime.GVISOR
