"""Users and teams."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from . import audit
from .config import MIN_PASSWORD_LENGTH, USERNAME_PATTERN
from .db import Database
from .errors import NotFound, PermissionDenied, ValidationError
from .policy import TEAM_ROLES, Actor, can_manage_team
from .security import hash_password

USER_ROLES = ("admin", "member")


@dataclass(frozen=True)
class UserInfo:
    id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    created_at: str


@dataclass(frozen=True)
class TeamInfo:
    id: int
    name: str
    description: str
    my_role: str | None  # None for admins who aren't members


@dataclass(frozen=True)
class Member:
    user_id: int
    username: str
    display_name: str
    role: str


def _require_admin(actor: Actor) -> None:
    if not actor.is_admin:
        raise PermissionDenied("Administrator access required.")


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")


class DirectoryService:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- identity ----------------------------------------------------------------------------
    def user_count(self) -> int:
        with self._db.connection() as conn:
            return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def bootstrap_admin(self, username: str, password: str) -> bool:
        """Create the first admin if (and only if) no users exist. Returns whether it did."""
        _check_password(password)
        with self._db.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")  # serialise concurrent starts
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
                return False
            cur = conn.execute(
                "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, 'admin')",
                (username, username, hash_password(password)),
            )
            audit.record(conn, None, "bootstrap_admin", "user", cur.lastrowid, username, actor_name="system")
        return True

    def credentials(self, username: str) -> sqlite3.Row | None:
        with self._db.connection() as conn:
            return conn.execute(
                "SELECT id, username, password_hash, is_active FROM users WHERE username = ?",
                (username.strip(),),
            ).fetchone()

    def load_actor(self, user_id: int) -> Actor | None:
        """Fresh actor (role + memberships) or None if the user is gone/deactivated."""
        with self._db.connection() as conn:
            user = conn.execute(
                "SELECT id, username, display_name, role FROM users WHERE id = ? AND is_active = 1",
                (user_id,),
            ).fetchone()
            if user is None:
                return None
            memberships = {
                r["team_id"]: r["role"]
                for r in conn.execute("SELECT team_id, role FROM team_members WHERE user_id = ?", (user_id,))
            }
        return Actor(user["id"], user["username"], user["display_name"], user["role"], memberships)

    # ---- user administration ----------------------------------------------------------------
    def create_user(self, actor: Actor, username: str, display_name: str, password: str, role: str = "member") -> int:
        _require_admin(actor)
        username, display_name = username.strip(), display_name.strip()
        if not USERNAME_PATTERN.match(username):
            raise ValidationError("Username must be 3-64 characters: letters, digits, . _ -")
        if not display_name:
            raise ValidationError("Display name is required.")
        if role not in USER_ROLES:
            raise ValidationError("Unknown role.")
        _check_password(password)
        try:
            with self._db.connection() as conn:
                cur = conn.execute(
                    "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
                    (username, display_name, hash_password(password), role),
                )
                audit.record(conn, actor, "create_user", "user", cur.lastrowid, f"{username} ({role})")
                return int(cur.lastrowid)
        except sqlite3.IntegrityError:
            raise ValidationError("That username is already taken.") from None

    def list_users(self, actor: Actor) -> list[UserInfo]:
        _require_admin(actor)
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id, username, display_name, role, is_active, created_at FROM users ORDER BY username"
            ).fetchall()
        return [UserInfo(**{**dict(r), "is_active": bool(r["is_active"])}) for r in rows]

    def set_active(self, actor: Actor, user_id: int, active: bool) -> None:
        _require_admin(actor)
        with self._db.connection() as conn:
            if not active:
                self._guard_last_admin(conn, user_id)
            self._update_user(conn, user_id, "is_active = ?", int(active))
            audit.record(conn, actor, "activate_user" if active else "deactivate_user", "user", user_id)

    def set_role(self, actor: Actor, user_id: int, role: str) -> None:
        _require_admin(actor)
        if role not in USER_ROLES:
            raise ValidationError("Unknown role.")
        with self._db.connection() as conn:
            if role != "admin":
                self._guard_last_admin(conn, user_id)
            self._update_user(conn, user_id, "role = ?", role)
            audit.record(conn, actor, "set_role", "user", user_id, role)

    def reset_password(self, actor: Actor, user_id: int, password: str) -> None:
        _require_admin(actor)
        _check_password(password)
        with self._db.connection() as conn:
            self._update_user(conn, user_id, "password_hash = ?", hash_password(password))
            audit.record(conn, actor, "reset_password", "user", user_id)

    @staticmethod
    def _update_user(conn: sqlite3.Connection, user_id: int, assignment: str, value: object) -> None:
        if conn.execute(f"UPDATE users SET {assignment} WHERE id = ?", (value, user_id)).rowcount != 1:  # noqa: S608
            raise NotFound("User not found.")

    @staticmethod
    def _guard_last_admin(conn: sqlite3.Connection, user_id: int) -> None:
        """Refuse to demote/deactivate the last active admin (would lock everyone out)."""
        others = conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?", (user_id,)
        ).fetchone()[0]
        target = conn.execute("SELECT role, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
        if target and target["role"] == "admin" and target["is_active"] and others == 0:
            raise ValidationError("You can't remove the last active administrator.")

    # ---- teams ------------------------------------------------------------------------------
    def create_team(self, actor: Actor, name: str, description: str = "") -> int:
        _require_admin(actor)
        name = name.strip()
        if not name or len(name) > 100:
            raise ValidationError("Team name is required (max 100 characters).")
        try:
            with self._db.connection() as conn:
                cur = conn.execute("INSERT INTO teams (name, description) VALUES (?, ?)", (name, description.strip()))
                audit.record(conn, actor, "create_team", "team", cur.lastrowid, name)
                return int(cur.lastrowid)
        except sqlite3.IntegrityError:
            raise ValidationError("A team with that name already exists.") from None

    def list_teams(self, actor: Actor) -> list[TeamInfo]:
        with self._db.connection() as conn:
            rows = conn.execute("SELECT id, name, description FROM teams ORDER BY name").fetchall()
        teams = [TeamInfo(r["id"], r["name"], r["description"], actor.memberships.get(r["id"])) for r in rows]
        return teams if actor.is_admin else [t for t in teams if t.my_role is not None]

    def members(self, actor: Actor, team_id: int) -> list[Member]:
        if not (actor.is_admin or team_id in actor.memberships):
            raise NotFound("Team not found.")
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT u.id AS user_id, u.username, u.display_name, m.role FROM team_members m "
                "JOIN users u ON u.id = m.user_id WHERE m.team_id = ? AND u.is_active = 1 ORDER BY u.display_name",
                (team_id,),
            ).fetchall()
        return [Member(**dict(r)) for r in rows]

    def set_member(self, actor: Actor, team_id: int, user_id: int, role: str) -> None:
        if not can_manage_team(actor, team_id):
            raise PermissionDenied("Only team owners and administrators can manage membership.")
        if role not in TEAM_ROLES:
            raise ValidationError("Unknown team role.")
        with self._db.connection() as conn:
            if not conn.execute("SELECT 1 FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone():
                raise NotFound("User not found.")
            if not conn.execute("SELECT 1 FROM teams WHERE id = ?", (team_id,)).fetchone():
                raise NotFound("Team not found.")
            conn.execute(
                "INSERT INTO team_members (team_id, user_id, role) VALUES (?, ?, ?) "
                "ON CONFLICT(team_id, user_id) DO UPDATE SET role = excluded.role",
                (team_id, user_id, role),
            )
            audit.record(conn, actor, "set_member", "team", team_id, f"user {user_id} -> {role}")

    def remove_member(self, actor: Actor, team_id: int, user_id: int) -> None:
        if not can_manage_team(actor, team_id):
            raise PermissionDenied("Only team owners and administrators can manage membership.")
        with self._db.connection() as conn:
            conn.execute("DELETE FROM team_members WHERE team_id = ? AND user_id = ?", (team_id, user_id))
            audit.record(conn, actor, "remove_member", "team", team_id, f"user {user_id}")

    def assignable_users(self, actor: Actor) -> list[Member]:
        """Active users that a team owner/admin may add to a team (role field is unused)."""
        if not (actor.is_admin or "owner" in actor.memberships.values()):
            raise PermissionDenied("Only team owners and administrators can add members.")
        with self._db.connection() as conn:
            rows = conn.execute(
                "SELECT id AS user_id, username, display_name, '' AS role FROM users WHERE is_active = 1 "
                "ORDER BY display_name"
            ).fetchall()
        return [Member(**dict(r)) for r in rows]
