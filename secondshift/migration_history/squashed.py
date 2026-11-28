from typing import Any

from django.core.management.base import CommandError
from django.core.management.commands import migrate
from django.db import connections
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

# The last release whose migrations the 0.1.0 squash replaces.
LAST_UNSQUASHED_RELEASE = "0.1.0b17"


def partly_applied(using: str) -> list[str]:
    """Squashed migrations whose replaced migrations are only partly applied.

    Django skips such a migration, or applies it over tables that already
    exist, so the database is left behind or broken.
    """
    applied = MigrationRecorder(connections[using]).applied_migrations()
    loader = MigrationLoader(None, ignore_no_migrations=True)
    found = []
    for (app, name), migration in loader.disk_migrations.items():
        done = [key in applied for key in migration.replaces]
        if any(done) and not all(done):
            found.append(f"{app}.{name}")
    return sorted(found)


class GuardedMigrateCommand(migrate.Command):
    """Django's migrate, after checking the squashed migrations.

    The check runs first, because Django fails while it plans the run, or
    skips the app, on such a database.
    """

    def handle(self, *args: Any, **options: Any) -> None:
        if found := partly_applied(options["database"]):
            raise CommandError(
                "This database stopped partway through migrations that "
                f"{', '.join(found)} now replace. Nothing was changed. Upgrade "
                f"to SecondShift {LAST_UNSQUASHED_RELEASE} first, run migrate, "
                "then upgrade to this release."
            )
        super().handle(*args, **options)
