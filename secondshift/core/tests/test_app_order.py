"""Apps depend on each other in one direction.

A domain module imports only its own app and the ones before it. The HTTP and
composition files may import any app. See docs/backend-architecture.md.
"""

from secondshift.core.tests.test_runner_boundary import (
    PACKAGE,
    relative,
    secondshift_imports,
    source_files,
)

ORDER = [
    "fleet",
    "workspaces",
    "connections",
    "repositories",
    "jobs",
    "gateway",
    "runs",
    "triggers",
    "mcp_server",
    "core",
]
COMPOSITION = {"api", "management", "tools"}
COMPOSITION_FILES = {
    "api.py",
    "schemas.py",
    "serialization.py",
    "admin.py",
    "urls.py",
}
# Imports from a later app that are still there. Remove an entry with its
# import, and add none.
KNOWN = {
    ("connections/agents.py", "secondshift.runs.constants"),
    ("connections/agents.py", "secondshift.runs.orchestration.dbos_runtime"),
    ("jobs/limits.py", "secondshift.gateway.estimate"),
    ("jobs/limits.py", "secondshift.gateway.pricing"),
    ("jobs/limits.py", "secondshift.runs.models"),
}


def later_imports() -> set[tuple[str, str]]:
    found = set()
    for position, app in enumerate(ORDER):
        later = set(ORDER[position + 1 :])
        for path in source_files(PACKAGE / app):
            parts = path.relative_to(PACKAGE / app).parts
            if parts[0] in COMPOSITION or path.name in COMPOSITION_FILES:
                continue
            for module in secondshift_imports(path):
                if module.split(".")[1] in later:
                    found.add((relative(path), module))
    return found


def test_domain_modules_import_only_earlier_apps() -> None:
    assert later_imports() == KNOWN
