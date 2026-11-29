import itertools

import pytest

from snippethub import policy
from snippethub.errors import Conflict, NotFound, PermissionDenied, ValidationError

from .conftest import draft


def _seed_every_combination(world, people):
    """Insert one asset for every (owner, visibility, team, approval) combination, bypassing the service."""
    combos = [("private", None, "none"), ("team", people.eng, "none"), ("team", people.ops, "none"),
              ("org", None, "pending"), ("org", None, "approved"), ("org", None, "rejected")]  # fmt: skip
    with world.db.connection() as conn:
        for owner, (vis, team, status) in itertools.product((people.alice, people.erin), combos):
            conn.execute(
                "INSERT INTO assets (kind, title, body, visibility, team_id, owner_id, approval_status) "
                "VALUES ('text', 't', 'b', ?, ?, ?, ?)", (vis, team, owner.id, status))  # fmt: skip
        # a soft-deleted one must never show up for anybody
        conn.execute("INSERT INTO assets (kind, title, body, visibility, owner_id, deleted_at) "
                     "VALUES ('text', 'gone', 'b', 'org', 1, CURRENT_TIMESTAMP)")  # fmt: skip


def test_sql_visibility_filter_agrees_with_policy_for_every_actor_and_asset(world, people):
    _seed_every_combination(world, people)
    everything = world.assets.search(world.admin, limit=1000)
    assert len(everything) == 12  # 2 owners x 6 combos, deleted one excluded
    actors = [world.admin, people.alice, people.bob, people.carol, people.dave, people.erin,
              world.user("frank")]  # fmt: skip
    for actor in actors:
        expected = {a.id for a in everything if policy.can_view(actor, a)}
        actual = {a.id for a in world.assets.search(actor, limit=1000)}
        assert actual == expected, actor.username
        for a in everything:  # get() must agree with search()
            assert (world.assets.get(actor, a.id) is not None) == (a.id in expected)


def test_private_items_are_invisible_not_forbidden(world, people):
    aid = world.asset(people.alice)
    assert world.assets.get(people.bob, aid) is None
    for call in (lambda: world.assets.update(people.bob, aid, draft(), expected_version=1),
                 lambda: world.assets.delete(people.bob, aid),
                 lambda: world.assets.history(people.bob, aid)):  # fmt: skip
        with pytest.raises(NotFound):  # same error as for an id that never existed
            call()
    with pytest.raises(NotFound):
        world.assets.delete(people.bob, 9999)


def test_team_roles_viewer_reads_editor_edits_owner_deletes(world, people):
    aid = world.asset(people.carol, visibility="team", team_id=people.eng)
    assert world.assets.get(people.bob, aid)  # viewer can read
    with pytest.raises(PermissionDenied):
        world.assets.update(
            people.bob, aid, draft(title="x", visibility="team", team_id=people.eng), expected_version=1
        )
    assert (
        world.assets.update(
            people.carol,
            aid,
            draft(title="by carol", visibility="team", team_id=people.eng),
            expected_version=1,
        )
        == 2
    )
    with pytest.raises(PermissionDenied):
        world.assets.delete(people.bob, aid)
    world.assets.delete(people.dave, aid)  # team owner may delete others' items
    assert world.assets.get(people.carol, aid) is None


def test_outsiders_cannot_see_or_publish_to_a_team(world, people):
    aid = world.asset(people.carol, visibility="team", team_id=people.eng)
    assert world.assets.get(people.erin, aid) is None
    with pytest.raises(PermissionDenied):  # viewer can't publish to team
        world.asset(people.bob, visibility="team", team_id=people.eng)
    with pytest.raises(PermissionDenied):  # non-member can't either
        world.asset(people.alice, visibility="team", team_id=people.eng)


def test_cannot_move_an_item_into_a_team_you_cannot_publish_to(world, people):
    aid = world.asset(people.erin)
    with pytest.raises(PermissionDenied):
        world.assets.update(people.erin, aid, draft(visibility="team", team_id=people.eng), expected_version=1)


def test_membership_changes_take_effect_immediately(world, people):
    aid = world.asset(people.carol, visibility="team", team_id=people.eng)
    assert world.assets.get(people.bob, aid)
    world.directory.remove_member(world.admin, people.eng, people.bob.id)
    assert world.assets.get(world.actor(people.bob.id), aid) is None


def test_org_approval_workflow(world, people):
    aid = world.asset(people.alice, kind="prompt", visibility="org")
    assert world.assets.get(people.alice, aid).approval_status == "pending"
    assert world.assets.get(people.bob, aid) is None  # not published yet
    assert [a.id for a in world.assets.pending_approvals(world.admin)] == [aid]

    world.assets.decide(world.admin, aid, approve=True)
    assert world.assets.get(people.bob, aid).approval_status == "approved"

    # a non-admin edit sends it back to review and hides it again
    world.assets.update(
        people.alice,
        aid,
        draft(kind="prompt", title="v2", visibility="org", language="plaintext"),
        expected_version=1,
    )
    assert world.assets.get(people.bob, aid) is None
    # an admin author's own org content is approved immediately
    assert world.assets.get(world.admin, world.asset(world.admin, visibility="org")).approval_status == "approved"


def test_rejection_keeps_item_visible_to_owner_only_and_resubmission_works(world, people):
    aid = world.asset(people.alice, visibility="org")
    world.assets.decide(world.admin, aid, approve=False)
    assert world.assets.get(people.alice, aid).approval_status == "rejected"
    assert world.assets.get(people.bob, aid) is None
    world.assets.update(people.alice, aid, draft(visibility="org", title="fixed"), expected_version=1)
    assert world.assets.get(people.alice, aid).approval_status == "pending"


def test_only_admins_review_and_only_pending_items_can_be_decided(world, people):
    aid = world.asset(people.alice, visibility="org")
    with pytest.raises(PermissionDenied):
        world.assets.decide(people.alice, aid, approve=True)  # no self-approval
    with pytest.raises(PermissionDenied):
        world.assets.pending_approvals(people.alice)
    world.assets.decide(world.admin, aid, approve=True)
    with pytest.raises(NotFound):
        world.assets.decide(world.admin, aid, approve=False)  # already decided


def test_versions_history_and_restore_never_rewrite_history(world, people):
    aid = world.asset(people.alice, title="one", body="a")
    world.assets.update(people.alice, aid, draft(title="two", body="b"), expected_version=1)
    new = world.assets.restore_version(people.alice, aid, 1, expected_version=2)
    assert new == 3
    current = world.assets.get(people.alice, aid)
    assert (current.title, current.body, current.version) == ("one", "a", 3)
    history = world.assets.history(people.alice, aid)
    assert [(v.version, v.title) for v in history] == [(3, "one"), (2, "two"), (1, "one")]
    assert history[0].edited_by == "Alice"


def test_concurrent_edits_are_detected_not_overwritten(world, people):
    aid = world.asset(people.carol, visibility="team", team_id=people.eng, body="original")
    mine = draft(body="carol's edit", visibility="team", team_id=people.eng)
    theirs = draft(body="dave's edit", visibility="team", team_id=people.eng)
    world.assets.update(people.dave, aid, theirs, expected_version=1)  # dave saves first
    with pytest.raises(Conflict):
        world.assets.update(people.carol, aid, mine, expected_version=1)  # carol started from v1
    assert world.assets.get(people.carol, aid).body == "dave's edit"
    with pytest.raises(Conflict):
        world.assets.restore_version(people.carol, aid, 1, expected_version=1)


def test_item_type_is_immutable(world, people):
    aid = world.asset(people.alice, kind="code")
    with pytest.raises(ValidationError):
        world.assets.update(people.alice, aid, draft(kind="prompt", language="plaintext"), expected_version=1)


def test_soft_delete_hides_item_but_keeps_data_and_audit_trail(world, people):
    aid = world.asset(people.alice, title="secret-title")
    world.assets.delete(people.alice, aid)
    assert world.assets.get(people.alice, aid) is None and world.assets.get(world.admin, aid) is None
    assert world.assets.search(people.alice) == []
    with world.db.connection() as conn:
        assert conn.execute("SELECT deleted_at FROM assets WHERE id = ?", (aid,)).fetchone()[0] is not None
        assert conn.execute("SELECT COUNT(*) FROM asset_versions WHERE asset_id = ?", (aid,)).fetchone()[0] == 1
    assert any(e.action == "delete" and "secret-title" in e.detail for e in world.audit.recent(world.admin))


def test_search_filters_scope_kind_tag_and_wildcards(world, people):
    world.asset(
        people.carol,
        kind="prompt",
        title="100% prompt",
        visibility="team",
        team_id=people.eng,
        tags="Sales, ai",
    )
    world.asset(people.carol, kind="code", title="py tool", tags="py")
    world.asset(people.carol, kind="code", title="python tool", tags="python")
    titles = lambda **kw: sorted(a.title for a in world.assets.search(people.carol, **kw))  # noqa: E731
    assert titles(kind="prompt") == ["100% prompt"]
    assert titles(scope=people.eng) == ["100% prompt"]
    assert titles(scope="mine") == ["100% prompt", "py tool", "python tool"]
    assert titles(tag="py") == ["py tool"]  # whole tags only
    assert titles(query="100%") == ["100% prompt"] and titles(query="_") == []
    assert world.assets.search(people.bob, scope="mine") == []


def test_audit_log_is_admin_only_and_records_writes(world, people):
    aid = world.asset(people.alice)
    world.assets.update(people.alice, aid, draft(title="n"), expected_version=1)
    actions = [(e.action, e.actor_name) for e in world.audit.recent(world.admin)]
    assert ("create", "alice") in actions and ("update", "alice") in actions
    with pytest.raises(PermissionDenied):
        world.audit.recent(people.alice)
