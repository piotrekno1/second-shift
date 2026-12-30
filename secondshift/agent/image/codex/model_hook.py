"""Codex calls this when a session starts, to note the model it runs on.

Codex picks a model itself when the login's owner chose none, and its event
stream doesn't name it. The hook's input does. This writes the name to the file
given as its argument, where events.py reads it.

Codex adds what a hook prints to the model's context, and shows a failed hook
as an error. So this prints nothing, and always exits cleanly.

Codex runs this file by path, so it uses only the standard library.
"""

import contextlib
import json
import sys
from pathlib import Path


def main() -> None:
    with contextlib.suppress(Exception):
        model = json.load(sys.stdin)["model"]
        target = Path(sys.argv[1])
        # Renamed into place, so a reader never sees half a name.
        staging = target.with_suffix(".new")
        staging.write_text(model)
        staging.replace(target)


if __name__ == "__main__":
    main()
