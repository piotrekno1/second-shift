"""Queries and writes on registered runners and the logins they are home to."""

from datetime import timedelta

from django.db.models import DateTimeField, ExpressionWrapper
from django.db.models.functions import Now
from django.utils import timezone

from secondshift.fleet.models import LoginHome, Runner


def all_runners() -> list[Runner]:
    return list(Runner.objects.order_by("name"))


def runner_sandboxes() -> set[str]:
    """How the runners that are not down isolate sandboxes, as they last said.
    Each runner sets its own. Empty for one that hasn't said."""
    return set(
        Runner.objects.exclude(state=Runner.State.DOWN).values_list(
            "sandbox", flat=True
        )
    )


def runners_offer_agents() -> bool:
    """Whether a runner that is not down said it runs Claude Code and Codex."""
    return Runner.objects.exclude(state=Runner.State.DOWN).filter(agents=True).exists()


def several_runners() -> bool:
    return Runner.objects.all()[:2].count() > 1


def find_runner(name: str) -> Runner | None:
    return Runner.objects.filter(name=name).first()


def create_runner(
    name: str, url: str, token: str, pool: str, max_sessions: int | None
) -> Runner:
    return Runner.objects.create(
        name=name, url=url, token=token, pool=pool, max_sessions=max_sessions
    )


def upsert_runner_address(name: str, url: str, token: str) -> Runner:
    """Create the runner, or point an existing one at this address and token.

    Its state, pool and capacity stay as they are.
    """
    runner, _ = Runner.objects.update_or_create(
        name=name, defaults={"url": url, "token": token}
    )
    return runner


def set_runner_state(name: str, state: str) -> bool:
    """True when a runner with this name exists."""
    updated = Runner.objects.filter(name=name).update(
        state=state, updated_at=timezone.now()
    )
    return bool(updated)


def delete_runner(name: str) -> bool:
    """True when a runner with this name existed."""
    deleted, _ = Runner.objects.filter(name=name).delete()
    return bool(deleted)


def database_time_ago(seconds: int) -> ExpressionWrapper:
    """The database's time, this many seconds ago.

    Health times are stamped and compared on the database's clock, so a
    control-plane host whose clock is off can't move a runner's thresholds.
    """
    return ExpressionWrapper(
        Now() - timedelta(seconds=seconds), output_field=DateTimeField()
    )


def lock_runners_in(pool: str, state: str, failing_for: int) -> list[Runner]:
    """Lock these runners for this transaction, oldest first.

    Runners whose checks have been failing for `failing_for` seconds or more
    are left out. Every caller locks in the same order, so placements never
    deadlock.
    """
    return list(
        Runner.objects.select_for_update()
        .filter(pool=pool, state=state)
        .exclude(failing_since__lte=database_time_ago(failing_for))
        .order_by("pk")
    )


def runners_in_pool(pool: str) -> list[Runner]:
    return list(Runner.objects.filter(pool=pool).order_by("pk"))


def set_runner_environments(
    runner_id: int,
    images: dict[str, str],
    default: str,
    agents: bool | None,
    sandbox: str,
    build: str,
) -> None:
    Runner.objects.filter(pk=runner_id).update(
        environments=sorted(images),
        images=images,
        default_environment=default,
        agents=agents,
        sandbox=sandbox,
        build=build,
    )


def login_home(credential_key: str) -> LoginHome | None:
    return (
        LoginHome.objects.select_related("runner")
        .filter(credential_key=credential_key)
        .first()
    )


def set_login_home(credential_key: str, runner: Runner) -> None:
    LoginHome.objects.update_or_create(
        credential_key=credential_key, defaults={"runner": runner}
    )


def pin_provisioning_key(runner_id: int, key: str) -> bool:
    """Keep the runner's first key. False when it already had one."""
    updated = Runner.objects.filter(pk=runner_id, provisioning_key="").update(
        provisioning_key=key
    )
    return bool(updated)


def replace_provisioning_key(runner_id: int, key: str) -> None:
    Runner.objects.filter(pk=runner_id).update(
        provisioning_key=key, updated_at=timezone.now()
    )


def pinned_provisioning_key(runner_id: int) -> str:
    return Runner.objects.values_list("provisioning_key", flat=True).get(pk=runner_id)


def mark_runner_failing(runner_id: int) -> None:
    """Record, on the database's clock, when its checks started failing.

    A later failure keeps the first time.
    """
    Runner.objects.filter(pk=runner_id, failing_since__isnull=True).update(
        failing_since=Now()
    )


def mark_runner_answering(runner_id: int) -> bool:
    """Clear its failing time. True when it had one."""
    updated = Runner.objects.filter(pk=runner_id, failing_since__isnull=False).update(
        failing_since=None
    )
    return bool(updated)


def runners_failing_for(seconds: int) -> list[Runner]:
    """Runners whose checks have been failing for this many seconds or more."""
    return list(
        Runner.objects.filter(failing_since__lte=database_time_ago(seconds)).order_by(
            "pk"
        )
    )
