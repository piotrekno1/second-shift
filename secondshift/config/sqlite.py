"""How SecondShift opens a SQLite database, in the control plane and the runner."""

from typing import Any

# Several processes and threads share one file. WAL lets reads run during a
# write, IMMEDIATE transactions and a timeout make writers wait their turn
# instead of failing with "database is locked".
SQLITE_OPTIONS: dict[str, Any] = {
    "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
    "transaction_mode": "IMMEDIATE",
    "timeout": 20,
}
