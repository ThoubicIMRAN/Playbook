"""End-to-end UI tests: several browser sessions (AppTest instances) share one database."""

import os
from pathlib import Path

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from snippethub.models import KIND_LABELS
from snippethub.ui import state

from .conftest import PW, World, draft

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def world(tmp_path, monkeypatch):
    st.cache_resource.clear()
    for key in [k for k in os.environ if k.startswith("HUB_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("HUB_DB_PATH", str(tmp_path / "hub.db"))
    yield World(tmp_path)  # bootstraps admin "root"; same DB file the app will open
    st.cache_resource.clear()


@pytest.fixture
def team(world):
    eng = world.team("Eng")
    return type("T", (), {
        "id": eng,
        "viewer": world.join(eng, world.user("vera"), "viewer"),
        "editor": world.join(eng, world.user("eddie"), "editor"),
        "owner": world.join(eng, world.user("olga"), "owner"),
    })  # fmt: skip


def session(username=None, password=PW) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=30).run()
    if username:
        at.text_input[0].set_value(username)
        at.text_input[1].set_value(password)
        next(b for b in at.button if b.label == "Log in").click().run()
        assert not at.exception, at.exception
    return at


def titles(at):
    return [e.label for e in at.expander]


def go(at, page):
    at.sidebar.radio(key=state.NAV).set_value(page).run()
    assert not at.exception, at.exception
    return at


def submit(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception, at.exception
    return at


def has_button(at, key):
    return any(b.key == key for b in at.button)  # AppTest raises KeyError for a missing key


def by_label(widgets, label):
    return next(w for w in widgets if w.label == label)


def choose(select, label):
    select.select_index(select.options.index(label))


def create_item(at, *, kind="code", title="Item", body="x = 1", visibility=None, tags=""):
    go(at, state.PAGE_EDITOR)
    if kind != "code":
        choose(at.selectbox(key="new_kind"), KIND_LABELS[kind])
        at.run()
    by_label(at.text_input, "Title *").set_value(title)
    by_label(at.text_area, "Content *").set_value(body)
    by_label(at.text_input, "Tags").set_value(tags)
    if visibility:
        by_label(at.selectbox, "Who can see this?").select(visibility)  # raw value: the widget has a format_func
    return submit(at, "💾 Save")


# ---------------------------------------------------------------------------------------------
def test_login_failures_are_generic_and_success_shows_library(world):
    at = session()
    at.text_input[0].set_value("root")
    at.text_input[1].set_value("nope")
    submit(at, "Log in")
    assert any("Invalid username or password" in e.value for e in at.error)
    at.text_input[1].set_value(PW)
    submit(at, "Log in")
    assert at.sidebar.radio(key=state.NAV).value == state.PAGE_LIBRARY


def test_env_bootstrap_creates_first_admin_and_empty_install_shows_guidance(tmp_path, monkeypatch):
    st.cache_resource.clear()
    for key in [k for k in os.environ if k.startswith("HUB_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("HUB_DB_PATH", str(tmp_path / "fresh.db"))
    assert any("HUB_ADMIN_PASSWORD" in e.value for e in session().error)  # no open setup screen

    st.cache_resource.clear()
    monkeypatch.setenv("HUB_ADMIN_PASSWORD", "bootstrap-password-1")
    at = session("admin", "bootstrap-password-1")
    assert state.USER_ID in at.session_state
    st.cache_resource.clear()


def test_navigation_is_role_aware(world):
    world.user("mia")
    member, admin = session("mia"), session("root")
    for page in (state.PAGE_APPROVALS, state.PAGE_USERS, state.PAGE_AUDIT):
        assert page not in member.sidebar.radio(key=state.NAV).options
        assert page in admin.sidebar.radio(key=state.NAV).options


def test_private_items_stay_private_between_sessions(world):
    world.user("mia"), world.user("noah")
    mia = create_item(session("mia"), title="Mia private")
    assert titles(mia) and "Mia private" in titles(mia)[0]
    assert session("noah").expander == [] or all("Mia private" not in t for t in titles(session("noah")))


def test_org_content_needs_admin_approval_before_others_see_it(world):
    world.user("mia"), world.user("noah")
    mia = create_item(
        session("mia"), kind="prompt", title="Support tone", body="Be kind to {{customer}}", visibility="org"
    )
    assert any("approved" in s.value for s in mia.success)
    assert all("Support tone" not in t for t in titles(session("noah")))

    admin = go(session("root"), state.PAGE_APPROVALS)
    assert "Support tone" in admin.expander[0].label
    submit(admin, "✅ Approve")
    assert any("Approved" in s.value for s in admin.success)

    noah = session("noah")
    assert any("Support tone" in t for t in titles(noah))


def test_templates_expose_variable_fields_and_render_live(world):
    world.assets.create(
        world.admin,
        draft(
            kind="email",
            title="Welcome",
            subject="Hi {{name}}",
            language="plaintext",
            body="Dear {{name}}, welcome to {{company}}.",
            visibility="org",
        ),
    )
    at = session("root")
    assert {w.label for w in at.text_input if w.key and w.key.startswith("var_")} == {"name", "company"}
    at.text_input(key="var_1_name").set_value("Ana").run()
    at.text_input(key="var_1_company").set_value("Acme").run()
    shown = [c.value for c in at.code]
    assert "Hi Ana" in shown and "Dear Ana, welcome to Acme." in shown


def test_code_items_do_not_get_variable_fields(world):
    world.assets.create(world.admin, draft(title="Go template", body="{{ .Name }} and {{name}}"))
    assert not [w for w in session("root").text_input if w.key and w.key.startswith("var_")]


def test_edit_flow_prefills_and_saves_and_cancel_discards(world):
    world.user("mia")
    at = create_item(session("mia"), title="Original", body="a = 1")
    at.button(key="edit_1").click().run()
    assert at.sidebar.radio(key=state.NAV).value == state.PAGE_EDITOR
    assert by_label(at.text_input, "Title *").value == "Original"
    by_label(at.text_input, "Title *").set_value("Renamed")
    submit(at, "💾 Save")
    assert "Renamed" in at.expander[0].label

    at.button(key="edit_1").click().run()
    by_label(at.text_input, "Title *").set_value("Discarded")
    submit(at, "Cancel")
    assert "Renamed" in at.expander[0].label


def test_concurrent_edit_shows_conflict_and_keeps_the_other_persons_work(world, team):
    aid = world.asset(team.editor, title="Shared", visibility="team", team_id=team.id)
    ed = session("eddie")
    ed.button(key=f"edit_{aid}").click().run()  # ed opens v1 …
    world.assets.update(
        team.owner, aid, draft(title="Olga's version", visibility="team", team_id=team.id), expected_version=1
    )
    by_label(ed.text_input, "Title *").set_value("Ed's version")  # … olga saves v2 meanwhile
    submit(ed, "💾 Save")
    assert any("changed by someone else" in e.value for e in ed.error)
    assert world.assets.get(team.editor, aid).title == "Olga's version"


def test_team_buttons_follow_roles(world, team):
    by_olga = world.asset(team.owner, title="Olga's doc", visibility="team", team_id=team.id)
    by_eddie = world.asset(team.editor, title="Eddie's doc", visibility="team", team_id=team.id)
    viewer, editor, owner = session("vera"), session("eddie"), session("olga")

    for key in (f"edit_{by_olga}", f"delete_{by_olga}", f"edit_{by_eddie}", f"delete_{by_eddie}"):
        assert not has_button(viewer, key)  # viewers only read
    assert has_button(editor, f"edit_{by_olga}") and not has_button(editor, f"delete_{by_olga}")
    assert has_button(editor, f"delete_{by_eddie}")  # authors can delete their own
    assert has_button(owner, f"delete_{by_eddie}")  # team owners can delete anyone's


def test_delete_requires_confirmation_and_is_audited(world):
    world.user("mia")
    at = create_item(session("mia"), title="Doomed")
    at.button(key="delete_1").click().run()
    at.button(key="cancel_1").click().run()
    assert "Doomed" in at.expander[0].label  # cancel keeps it
    at.button(key="delete_1").click().run()
    at.button(key="confirm_1").click().run()
    assert not at.expander and any("Deleted" in s.value for s in at.success)
    assert any(e.action == "delete" for e in world.audit.recent(world.admin))


def test_history_toggle_and_restore(world):
    world.user("mia")
    at = create_item(session("mia"), title="First", body="one")
    at.button(key="edit_1").click().run()
    by_label(at.text_input, "Title *").set_value("Second")
    submit(at, "💾 Save")
    at.toggle(key="hist_1").set_value(True).run()
    at.button(key="restore_1_1").click().run()
    assert "First" in at.expander[0].label
    assert [v.version for v in world.assets.history(world.actor(2), 1)] == [3, 2, 1]


def test_team_owner_can_add_members_through_the_ui_and_viewer_sees_no_controls(world, team):
    zed = world.user("zed")
    olga = go(session("olga"), state.PAGE_TEAMS)
    picker = olga.selectbox(key=f"who_{team.id}")
    picker.select_index(next(i for i, o in enumerate(picker.options) if "zed" in o))
    submit(olga, "Save member")  # form values commit on submit, as in a real browser
    assert world.actor(zed.id).memberships == {team.id: "editor"}
    assert not [b for b in go(session("vera"), state.PAGE_TEAMS).button if b.label == "Save member"]


def test_deactivated_user_is_logged_out_on_next_interaction(world):
    mia = world.user("mia")
    at = session("mia")
    world.directory.set_active(world.admin, mia.id, False)
    at.run()
    assert state.USER_ID not in at.session_state and any("no longer active" in w.value for w in at.warning)


def test_expired_session_requires_login_again(world):
    at = session("root")
    at.session_state[state.SIGNED_IN_AT] = 0
    at.run()
    assert any("expired" in w.value for w in at.warning)


def test_admin_can_create_users_and_audit_log_survives_hostile_input(world):
    session().text_input[0].set_value("<b>x</b>").run()  # harmless no-op without submit
    bad = session()
    bad.text_input[0].set_value("<script>alert(1)</script>")
    bad.text_input[1].set_value("x")
    submit(bad, "Log in")
    admin = go(session("root"), state.PAGE_USERS)
    by_label(admin.text_input, "Username *").set_value("newbie")
    by_label(admin.text_input, "Display name *").set_value("New Bie")
    by_label(admin.text_input, "Initial password * (12+ characters)").set_value(PW)
    submit(admin, "Create user")
    assert any("Created user" in s.value for s in admin.success)
    assert session("newbie").sidebar.radio(key=state.NAV).value == state.PAGE_LIBRARY
    assert not go(session("root"), state.PAGE_AUDIT).exception


def test_invalid_configuration_is_reported_not_crashed(world, monkeypatch):
    st.cache_resource.clear()
    monkeypatch.setenv("HUB_SESSION_DURATION", "whenever")
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception and any("HUB_SESSION_DURATION" in e.value for e in at.error)


def test_user_supplied_titles_cannot_inject_markdown_links_or_images(world):
    evil = "[click](http://evil.example) ![t](http://evil.example/p.png) **bold**"
    world.assets.create(
        world.admin, draft(title=evil, description="![px](http://evil.example/x.png)", visibility="org")
    )
    at = session("root")
    label = at.expander[0].label
    assert "](http://evil" not in label and r"\[click\]" in label  # every Markdown control char is escaped
    assert not [m for m in at.markdown if "](http://evil" in m.value and "\\](" not in m.value]
    assert at.text and "![px](http://evil.example/x.png)" in at.text[0].value  # description shown literally


def test_admin_manages_a_user_from_the_users_page(world):
    mia = world.user("mia")  # alphabetically before "root", so she is preselected
    admin = go(session("root"), state.PAGE_USERS)
    submit(admin, "Deactivate")
    assert not world.directory.load_actor(mia.id)
    admin = go(admin, state.PAGE_USERS)
    submit(admin, "Reactivate")
    assert world.directory.load_actor(mia.id)
    submit(admin, "Make admin")
    assert world.directory.load_actor(mia.id).is_admin


def test_admin_cannot_lock_everyone_out_via_the_ui(world):
    admin = go(session("root"), state.PAGE_USERS)  # root is the only user, hence preselected
    submit(admin, "Deactivate")
    assert any("last active administrator" in e.value for e in admin.error)
    assert world.directory.load_actor(1)


def test_admin_resets_a_password_and_user_can_log_in_with_it(world):
    world.user("mia")
    admin = go(session("root"), state.PAGE_USERS)
    admin.text_input(key="reset_pw").set_value("brand-new-password-9")
    submit(admin, "Set password")
    assert any("Password reset" in s.value for s in admin.success)
    assert state.USER_ID in session("mia", "brand-new-password-9").session_state


def test_admin_creates_a_team_and_it_appears(world):
    admin = go(session("root"), state.PAGE_TEAMS)
    by_label(admin.text_input, "Team name *").set_value("Platform")
    submit(admin, "Create team")
    assert any("Created team" in s.value for s in admin.success)
    assert any("Platform" in e.label for e in admin.expander)
    assert [t.name for t in world.directory.list_teams(world.admin)] == ["Platform"]


def test_user_changes_own_password_through_account_page(world):
    world.user("mia")
    mia = go(session("mia"), state.PAGE_ACCOUNT)
    by_label(mia.text_input, "Current password").set_value(PW)
    by_label(mia.text_input, "New password (12+ characters)").set_value("a-different-password-7")
    by_label(mia.text_input, "Confirm new password").set_value("a-different-password-7")
    submit(mia, "Change password")
    assert any("Password changed" in s.value for s in mia.success)
    assert state.USER_ID not in session("mia", PW).session_state  # old password dead
    assert state.USER_ID in session("mia", "a-different-password-7").session_state

    mia = go(session("mia", "a-different-password-7"), state.PAGE_ACCOUNT)
    by_label(mia.text_input, "Current password").set_value("a-different-password-7")
    by_label(mia.text_input, "New password (12+ characters)").set_value("another-long-password-1")
    by_label(mia.text_input, "Confirm new password").set_value("does-not-match-at-all")
    submit(mia, "Change password")
    assert any("do not match" in e.value for e in mia.error)


def test_team_owner_can_remove_a_member_and_audit_page_lists_events(world, team):
    olga = go(session("olga"), state.PAGE_TEAMS)
    olga.button(key=f"rm_{team.id}_{team.viewer.id}").click().run()
    assert not world.actor(team.viewer.id).memberships
    audit = go(session("root"), state.PAGE_AUDIT)
    assert audit.dataframe and any(row == "remove_member" for row in audit.dataframe[0].value["action"])
