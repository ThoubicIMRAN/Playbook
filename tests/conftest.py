from types import SimpleNamespace

import pytest

from snippethub.assets import AssetService
from snippethub.audit import AuditService
from snippethub.db import Database
from snippethub.directory import DirectoryService
from snippethub.models import AssetDraft

PW = "a-long-enough-password"


class World:
    """Small test harness: a database plus helpers to create users, teams and assets."""

    def __init__(self, tmp_path):
        self.db = Database(tmp_path / "hub.db")
        self.directory = DirectoryService(self.db)
        self.assets = AssetService(self.db)
        self.audit = AuditService(self.db)
        self.directory.bootstrap_admin("root", PW)
        self.admin = self.directory.load_actor(1)

    def user(self, name, role="member"):
        """Create a user and return a freshly loaded Actor."""
        return self.actor(self.directory.create_user(self.admin, name, name.title(), PW, role))

    def actor(self, user_id):
        return self.directory.load_actor(user_id)

    def team(self, name):
        return self.directory.create_team(self.admin, name)

    def join(self, team_id, actor, role):
        self.directory.set_member(self.admin, team_id, actor.id, role)
        return self.actor(actor.id)  # memberships are loaded per request, so reload

    def asset(self, actor, *, kind="code", title="T", body="x = 1", visibility="private", team_id=None, **kw):
        draft = AssetDraft.create(kind=kind, title=title, body=body, visibility=visibility, team_id=team_id,
                                  language=kw.pop("language", "python"), **kw)  # fmt: skip
        return self.assets.create(actor, draft)


def draft(**kw):
    base = dict(kind="code", title="T", body="x = 1", language="python")
    return AssetDraft.create(**{**base, **kw})


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def people(world):
    """alice (plain member), bob/carol/dave in team Eng as viewer/editor/owner, erin in team Ops only."""
    eng, ops = world.team("Eng"), world.team("Ops")
    alice = world.user("alice")
    bob = world.join(eng, world.user("bob"), "viewer")
    carol = world.join(eng, world.user("carol"), "editor")
    dave = world.join(eng, world.user("dave"), "owner")
    erin = world.join(ops, world.user("erin"), "editor")
    return SimpleNamespace(eng=eng, ops=ops, alice=alice, bob=bob, carol=carol, dave=dave, erin=erin)
