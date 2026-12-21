"""Open the pull request that releases a version of SecondShift.

    make release VERSION=0.3.0

Sets the version everywhere a release pins it, names the changelog's
Unreleased notes after a stable version, and opens a PR from a release
branch. Merging the PR publishes the release: the Release workflow sees the
new version on main, tags it and ships it.

Pass --local to edit the files without touching Git.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_PATTERN = re.compile(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?")
IMAGE_PINS = [
    ROOT / "deploy" / name / "compose.env.example"
    for name in ("production", "runner", "hosted")
]


def run(*command: str) -> str:
    return subprocess.run(
        command, cwd=ROOT, check=True, text=True, capture_output=True
    ).stdout.strip()


def replace_once(path: Path, pattern: str, replacement: str) -> None:
    text = path.read_text()
    updated, count = re.subn(pattern, replacement, text, count=1, flags=re.M)
    if count != 1:
        sys.exit(f"{path.relative_to(ROOT)}: no line matches {pattern!r}")
    path.write_text(updated)


def set_version(version: str) -> None:
    replace_once(ROOT / "pyproject.toml", r'^version = ".*"$', f'version = "{version}"')
    for path in IMAGE_PINS:
        replace_once(
            path,
            r"^(SECONDSHIFT_IMAGE=ghcr\.io/piotrekno1/second-shift:).*$",
            rf"\g<1>{version}",
        )
    run("uv", "lock")


def name_unreleased_notes(version: str) -> None:
    """Turn the Unreleased section into the version's, above a new empty one."""
    path = ROOT / "CHANGELOG.md"
    text = path.read_text()
    unreleased = re.search(r"^## Unreleased\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if unreleased is None:
        sys.exit("CHANGELOG.md has no ## Unreleased section.")
    if not unreleased.group(1).strip():
        sys.exit("CHANGELOG.md has nothing under ## Unreleased to release.")
    path.write_text(
        text.replace("## Unreleased\n", f"## Unreleased\n\n## {version}\n", 1)
    )


def open_pull_request(version: str, stable: bool) -> None:
    branch = f"release-{version}"
    if run("git", "status", "--porcelain"):
        sys.exit("Commit or stash your changes first.")
    run("git", "switch", "--create", branch, "origin/main")
    apply_edits(version, stable)
    run("git", "commit", "--all", "--message", f"Release {version}")
    run("git", "push", "--set-upstream", "origin", branch)
    kind = "stable release" if stable else "prerelease"
    body = (
        f"Merging this publishes SecondShift {version} as a {kind}. "
        "The Release workflow sees the new version on main, then builds, "
        f"tags `v{version}` and publishes the wheel, image and GitHub release."
    )
    print(run("gh", "pr", "create", "--title", f"Release {version}", "--body", body))


def apply_edits(version: str, stable: bool) -> None:
    if stable:
        name_unreleased_notes(version)
    set_version(version)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="for example 0.3.0 or 0.3.0rc1")
    parser.add_argument("--local", action="store_true", help="only edit the files")
    args = parser.parse_args()
    version = args.version.removeprefix("v")
    if not VERSION_PATTERN.fullmatch(version):
        sys.exit("Use X.Y.Z, X.Y.ZaN, X.Y.ZbN or X.Y.ZrcN.")
    run("git", "fetch", "origin", "main", "--tags")
    if run("git", "tag", "--list", f"v{version}"):
        sys.exit(f"v{version} is already released.")
    stable = version.replace(".", "").isdigit()
    if args.local:
        apply_edits(version, stable)
    else:
        open_pull_request(version, stable)


if __name__ == "__main__":
    main()
