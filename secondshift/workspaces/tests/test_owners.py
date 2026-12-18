import pytest

from secondshift.workspaces.owners import ensure_owner, get_owner, has_owner
from secondshift.workspaces.tests.factories import make_user


@pytest.mark.django_db
def test_has_owner_needs_the_local_workspace_not_just_any_user() -> None:
    make_user("signed-up-first")

    assert has_owner() is False
    ensure_owner()
    assert has_owner() is True
    assert get_owner().get_username() == "owner"
