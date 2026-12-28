"""Stands in for `docker` in the backup script tests.

Volumes are folders under $FAKE_DOCKER/volumes. A dump is valid when it starts
with DUMP and ends with END. Every call goes to $FAKE_DOCKER/calls. A call that
contains $FAKE_DOCKER_FAIL fails.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ["FAKE_DOCKER"])
VOLUMES = ROOT / "volumes"


def is_dump(content: str) -> bool:
    return content.startswith("DUMP") and content.endswith("END")


def run_container(args: list[str]) -> int:
    mounts: dict[str, str] = {}
    while args[0].startswith("-"):
        if args.pop(0) == "-v":
            source, target = args.pop(0).split(":")[:2]
            if not source.startswith("/"):
                (VOLUMES / source).mkdir(parents=True, exist_ok=True)
                source = str(VOLUMES / source)
            mounts[target] = source
    command = args[1:]
    for target, source in mounts.items():
        command = [
            source + part[len(target) :]
            if part == target or part.startswith(f"{target}/")
            else part
            for part in command
        ]
    if command[0] == "pg_restore":
        path = Path(command[-1])
        return 0 if path.exists() and is_dump(path.read_text()) else 1
    return subprocess.run(command, check=False).returncode


def run_compose(args: list[str]) -> int:
    extra = args.count("-f") > 1
    while args[0].startswith("-"):
        del args[:2]
    if args[0] == "config" and "--quiet" not in args:
        print(os.environ["FAKE_DOCKER_EXTRA" if extra else "FAKE_DOCKER_BASE"])
    if args[:2] == ["ps", "-aq"]:
        print("runner-container")
    elif args[0] == "ps":
        print("\n".join(os.environ["FAKE_DOCKER_RUNNING"].split()))
    if "pg_dump" in args:
        sys.stdout.write(f"DUMP {args[-1]} END")
    if "pg_restore" in args:
        content = sys.stdin.read()
        if not is_dump(content):
            return 1
        database = args[args.index("-d") + 1]
        (ROOT / f"{database}.restored").write_text(content)
    if args[0] == "up" and "postgres" in args:
        (VOLUMES / "secondshift_postgres_data").mkdir(parents=True)
    return 0


def main() -> int:
    args = sys.argv[1:]
    call = " ".join(args)
    with (ROOT / "calls").open("a") as calls:
        calls.write(f"{call} [RUNNER_ROOT={os.environ.get('RUNNER_ROOT', '')}]\n")
    fail = os.environ.get("FAKE_DOCKER_FAIL")
    if fail and fail in call:
        print("fake docker: failed", file=sys.stderr)
        return 1
    if args[:2] == ["volume", "ls"]:
        name = args[-1].removeprefix("name=^").removesuffix("$")
        if (VOLUMES / name).exists():
            print(name)
        return 0
    if args[0] == "inspect":
        print(os.environ["FAKE_DOCKER_RUNNER_MOUNT"])
    if args[0] == "create":
        lock = ROOT / args[args.index("--name") + 1]
        if lock.exists():
            return 1
        lock.touch()
    if args[0] == "rm":
        (ROOT / args[1]).unlink()
    if args[0] == "run":
        return run_container(args[1:])
    if args[0] == "compose":
        return run_compose(args[1:])
    return 0


sys.exit(main())
