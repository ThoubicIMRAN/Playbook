"""Authorisation rules as pure functions: the single source of truth for who may do what.

Rules
-----
* **admin** sees and edits everything and is the only approver of org-wide content.
* **private**: owner (and admins).
* **team**: members of that team can view; ``editor``/``owner`` members can edit.
* **org**: everyone can view once *approved*; until then only the owner and admins.
  Only the owner or an admin can edit it.
* Deleting: owner, admin, or an ``owner`` of the asset's team.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

TEAM_ROLES = ("viewer", "editor", "owner")
_WRITE_ROLES = frozenset({"editor", "owner"})


@dataclass(frozen=True)
class Actor:
    id: int
    username: str
    display_name: str
    role: str  # "admin" | "member"
    memberships: Mapping[int, str] = field(default_factory=dict)  # team_id -> team role

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class _AssetLike(Protocol):
    owner_id: int
    visibility: str
    team_id: int | None
    approval_status: str


def can_view(actor: Actor, asset: _AssetLike) -> bool:
    if actor.is_admin or asset.owner_id == actor.id:
        return True
    if asset.visibility == "org":
        return asset.approval_status == "approved"
    if asset.visibility == "team":
        return asset.team_id in actor.memberships
    return False


def can_edit(actor: Actor, asset: _AssetLike) -> bool:
    if actor.is_admin or asset.owner_id == actor.id:
        return True
    return asset.visibility == "team" and actor.memberships.get(asset.team_id) in _WRITE_ROLES


def can_delete(actor: Actor, asset: _AssetLike) -> bool:
    if actor.is_admin or asset.owner_id == actor.id:
        return True
    return asset.visibility == "team" and actor.memberships.get(asset.team_id) == "owner"


def can_publish_to_team(actor: Actor, team_id: int) -> bool:
    return actor.is_admin or actor.memberships.get(team_id) in _WRITE_ROLES


def can_manage_team(actor: Actor, team_id: int) -> bool:
    return actor.is_admin or actor.memberships.get(team_id) == "owner"
