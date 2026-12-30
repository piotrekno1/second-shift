"""Check that the default cache keeps what the sign-in limits need."""

import pytest
from django.core.cache import cache


@pytest.mark.django_db
def test_default_cache_keeps_active_sign_in_counters() -> None:
    # Django's own limit is 300 entries. Past it, active entries are deleted.
    keys = [f"allauth:rl:login_failed:{number}" for number in range(400)]
    for key in keys:
        cache.set(key, [1.0], timeout=300)

    assert len(cache.get_many(keys)) == len(keys)
