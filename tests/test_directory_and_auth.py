import pytest

from snippethub.auth import GENERIC_FAILURE, AuthService
from snippethub.errors import NotFound, PermissionDenied, ValidationError
from snippethub.security import ThrottleRegistry

from .conftest import PW


@pytest.fixture
def auth(world):
    return AuthService(world.db, world.directory, ThrottleRegistry(3, 60))


def test_bootstrap_creates_admin_exactly_once(world):
    assert world.directory.user_count() == 1
    assert world.directory.bootstrap_admin("other", PW) is False  # a later start can't add/replace admins
    assert world.directory.user_count() == 1


def test_only_admins_manage_users(world, people):
    for call in (lambda: world.directory.create_user(people.alice, "mallory", "M", PW),
                 lambda: world.directory.list_users(people.alice),
                 lambda: world.directory.set_role(people.alice, people.alice.id, "admin"),
                 lambda: world.directory.set_active(people.alice, people.bob.id, False),
                 lambda: world.directory.reset_password(people.alice, people.bob.id, PW),
                 lambda: world.directory.create_team(people.alice, "Mine")):  # fmt: skip
        with pytest.raises(PermissionDenied):
            call()


def test_user_validation_and_duplicates(world):
    with pytest.raises(ValidationError):
        world.directory.create_user(world.admin, "x", "X", PW)  # username too short
    with pytest.raises(ValidationError):
        world.directory.create_user(world.admin, "okname", "X", "short")  # weak password
    world.user("taken")
    with pytest.raises(ValidationError, match="taken"):
        world.directory.create_user(world.admin, "TAKEN", "Other", PW)  # case-insensitive


def test_last_active_admin_cannot_be_removed(world):
    with pytest.raises(ValidationError):
        world.directory.set_active(world.admin, world.admin.id, False)
    with pytest.raises(ValidationError):
        world.directory.set_role(world.admin, world.admin.id, "member")
    second = world.user("boss", "admin")
    world.directory.set_role(world.admin, second.id, "member")  # fine while another admin remains
    with pytest.raises(NotFound):
        world.directory.set_active(world.admin, 9999, False)


def test_team_management_rules(world, people):
    zed = world.user("zed")
    world.directory.set_member(people.dave, people.eng, zed.id, "editor")  # team owner can add
    with pytest.raises(PermissionDenied):
        world.directory.set_member(people.carol, people.eng, zed.id, "owner")  # editor can't
    with pytest.raises(PermissionDenied):
        world.directory.set_member(people.dave, people.ops, zed.id, "viewer")  # owner of Eng can't touch Ops
    with pytest.raises(ValidationError):
        world.directory.set_member(world.admin, people.eng, zed.id, "boss")
    assert {m.username for m in world.directory.members(people.bob, people.eng)} >= {
        "bob",
        "carol",
        "dave",
        "zed",
    }
    with pytest.raises(NotFound):
        world.directory.members(people.erin, people.eng)  # non-members can't list a roster
    assert [t.name for t in world.directory.list_teams(people.erin)] == ["Ops"]
    assert len(world.directory.list_teams(world.admin)) == 2
    with pytest.raises(PermissionDenied):
        world.directory.assignable_users(people.carol)
    assert world.directory.assignable_users(people.dave)


def test_deactivated_users_vanish_from_sessions_rosters_and_login(world, people, auth):
    world.directory.set_active(world.admin, people.bob.id, False)
    assert world.directory.load_actor(people.bob.id) is None  # live sessions die on next request
    assert "bob" not in {m.username for m in world.directory.members(people.carol, people.eng)}
    assert not auth.login("bob", PW).ok


def test_login_success_failures_and_generic_message(world, auth):
    ok = auth.login("ROOT", PW)  # username is case-insensitive
    assert ok.ok and ok.user_id == 1
    for who, pw in (("root", "wrong"), ("nobody", PW), ("", "")):
        outcome = auth.login(who, pw)
        assert not outcome.ok and outcome.message == GENERIC_FAILURE  # unknown user == wrong password
    actions = [e.action for e in world.audit.recent(world.admin)]
    assert "login" in actions and actions.count("login_failed") == 3


def test_lockout_is_per_username(world, auth):
    world.user("alice")
    for _ in range(3):
        auth.login("alice", "bad")
    assert "Too many" in auth.login("alice", PW).message  # even the right password is refused
    assert auth.login("root", PW).ok  # other users unaffected


def test_change_password(world, auth):
    assert not auth.change_password(world.admin, "wrong", "another-long-password").ok
    assert not auth.change_password(world.admin, PW, "short").ok
    assert auth.change_password(world.admin, PW, "another-long-password").ok
    assert not auth.login("root", PW).ok and auth.login("root", "another-long-password").ok


def test_hostile_usernames_are_stored_as_inert_text(world, auth):
    auth.login("<script>alert(1)</script>" * 10, "x")
    entry = next(e for e in world.audit.recent(world.admin) if e.action == "login_failed")
    assert len(entry.actor_name) <= 64


def test_every_login_path_pays_for_one_password_verification(world, auth, monkeypatch):
    """Unknown, deactivated and wrong-password logins must cost the same (no timing-based user enumeration)."""
    import snippethub.auth as auth_module

    world.directory.set_active(world.admin, world.user("gone").id, False)
    calls = []
    real = auth_module.verify_password
    monkeypatch.setattr(auth_module, "verify_password", lambda pw, stored: calls.append(stored) or real(pw, stored))
    for who in ("nobody", "gone", "root"):
        auth.login(who, "wrong-password-xyz")
    assert len(calls) == 3  # exactly one verification per attempt
    assert calls[0] == calls[1] != calls[2]  # unknown & deactivated use the dummy hash
