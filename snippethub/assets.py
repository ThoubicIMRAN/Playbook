"""Asset persistence: visibility-filtered queries, versioning, approvals.

Every method takes the acting :class:`Actor` explicitly and enforces :mod:`snippethub.policy`.
Anything the actor may not *see* is reported as :class:`NotFound`, never as "forbidden",
so existence of other people's private content doesn't leak.
"""

from __future__ import annotations

import sqlite3

from . import audit, policy
from .db import Database
from .errors import Conflict, NotFound, PermissionDenied, ValidationError
from .models import Asset, AssetDraft, AssetVersion
from .policy import Actor

DEFAULT_LIMIT = 100
_ESCAPE = " ESCAPE '\\'"
_BASE = (
    "SELECT a.*, u.display_name AS owner_name, t.name AS team_name FROM assets a "
    "JOIN users u ON u.id = a.owner_id LEFT JOIN teams t ON t.id = a.team_id"
)


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _visible_clause(actor: Actor) -> tuple[str, list]:
    """SQL equivalent of :func:`policy.can_view` (a test keeps the two in lock-step)."""
    if actor.is_admin:
        return "1 = 1", []
    parts = ["a.owner_id = ?", "(a.visibility = 'org' AND a.approval_status = 'approved')"]
    params: list = [actor.id]
    if actor.memberships:
        marks = ",".join("?" * len(actor.memberships))
        parts.append(f"(a.visibility = 'team' AND a.team_id IN ({marks}))")
        params += list(actor.memberships)
    return "(" + " OR ".join(parts) + ")", params


def _approval_for(actor: Actor, visibility: str) -> str:
    if visibility != "org":
        return "none"
    return "approved" if actor.is_admin else "pending"


def _snapshot(conn: sqlite3.Connection, asset_id: int, version: int, draft: AssetDraft, editor_id: int) -> None:
    conn.execute(
        "INSERT INTO asset_versions (asset_id, version, title, description, subject, body, language, tags, edited_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (asset_id, version, draft.title, draft.description, draft.subject, draft.body,
         draft.language, ",".join(draft.tags), editor_id),
    )  # fmt: skip


class AssetService:
    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- create / read ----------------------------------------------------------------------
    def create(self, actor: Actor, draft: AssetDraft) -> int:
        if draft.visibility == "team" and not policy.can_publish_to_team(actor, draft.team_id):
            raise PermissionDenied("You need editor access to the team to publish there.")
        with self._db.connection() as conn:
            cur = conn.execute(
                "INSERT INTO assets (kind, title, description, subject, body, language, tags, visibility, "
                "team_id, owner_id, approval_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (draft.kind, draft.title, draft.description, draft.subject, draft.body, draft.language,
                 ",".join(draft.tags), draft.visibility, draft.team_id, actor.id,
                 _approval_for(actor, draft.visibility)),
            )  # fmt: skip
            asset_id = int(cur.lastrowid)
            _snapshot(conn, asset_id, 1, draft, actor.id)
            audit.record(conn, actor, "create", "asset", asset_id, f"{draft.kind}/{draft.visibility}: {draft.title}")
        return asset_id

    def get(self, actor: Actor, asset_id: int) -> Asset | None:
        with self._db.connection() as conn:
            return self._load(conn, actor, asset_id)

    def search(
        self,
        actor: Actor,
        *,
        query: str = "",
        kind: str = "",
        scope: str | int = "all",
        tag: str = "",
        limit: int = DEFAULT_LIMIT,
    ) -> list[Asset]:
        visible, params = _visible_clause(actor)
        clauses = ["a.deleted_at IS NULL", visible]
        if kind:
            clauses.append("a.kind = ?")
            params.append(kind)
        if scope == "mine":
            clauses.append("a.owner_id = ?")
            params.append(actor.id)
        elif scope == "org":
            clauses.append("a.visibility = 'org'")
        elif isinstance(scope, int):
            clauses.append("a.team_id = ?")
            params.append(scope)
        if query.strip():
            pattern = f"%{_like_escape(query.strip())}%"
            cols = ("title", "description", "subject", "body")
            clauses.append("(" + " OR ".join(f"a.{c} LIKE ?{_ESCAPE}" for c in cols) + ")")
            params += [pattern] * len(cols)
        if tag.strip():
            clauses.append(f"(',' || REPLACE(LOWER(a.tags), ', ', ',') || ',') LIKE ?{_ESCAPE}")
            params.append(f"%,{_like_escape(tag.strip().lower())},%")
        sql = f"{_BASE} WHERE {' AND '.join(clauses)} ORDER BY a.updated_at DESC, a.id DESC LIMIT ?"  # noqa: S608
        with self._db.connection() as conn:
            rows = conn.execute(sql, [*params, limit]).fetchall()
        return [Asset.from_row(r) for r in rows]

    # ---- update / versions ------------------------------------------------------------------
    def update(self, actor: Actor, asset_id: int, draft: AssetDraft, *, expected_version: int) -> int:
        """Apply an edit and return the new version number.

        ``expected_version`` is the version the editor started from. If someone else saved in
        the meantime a :class:`Conflict` is raised instead of silently overwriting their work.
        """
        return self._update(actor, asset_id, draft, expected_version, "update", f"v{expected_version + 1}")

    def history(self, actor: Actor, asset_id: int) -> list[AssetVersion]:
        with self._db.connection() as conn:
            if self._load(conn, actor, asset_id) is None:
                raise NotFound("Item not found.")
            rows = conn.execute(
                "SELECT v.version, v.title, v.description, v.subject, v.body, v.language, v.tags, "
                "u.display_name AS edited_by, v.created_at FROM asset_versions v "
                "JOIN users u ON u.id = v.edited_by WHERE v.asset_id = ? ORDER BY v.version DESC",
                (asset_id,),
            ).fetchall()
        return [AssetVersion(**{**dict(r), "tags": tuple(t for t in r["tags"].split(",") if t)}) for r in rows]

    def restore_version(self, actor: Actor, asset_id: int, version: int, *, expected_version: int) -> int:
        """Re-apply an old version as a *new* version (history is never rewritten)."""
        current = self.get(actor, asset_id)
        if current is None:
            raise NotFound("Item not found.")
        old = next((v for v in self.history(actor, asset_id) if v.version == version), None)
        if old is None:
            raise NotFound("That version does not exist.")
        draft = AssetDraft.create(
            kind=current.kind, title=old.title, body=old.body, description=old.description,
            subject=old.subject, language=old.language, tags=old.tags,
            visibility=current.visibility, team_id=current.team_id,
        )  # fmt: skip
        return self._update(actor, asset_id, draft, expected_version, "restore", f"restored v{version}")

    def _update(
        self, actor: Actor, asset_id: int, draft: AssetDraft, expected_version: int, action: str, note: str
    ) -> int:
        with self._db.connection() as conn:
            current = self._load(conn, actor, asset_id)
            if current is None:
                raise NotFound("Item not found.")
            if not policy.can_edit(actor, current):
                raise PermissionDenied("You don't have permission to edit this item.")
            if draft.kind != current.kind:
                raise ValidationError("An item's type can't be changed after creation.")
            if draft.visibility == "team" and not policy.can_publish_to_team(actor, draft.team_id):
                raise PermissionDenied("You need editor access to the team to publish there.")
            new_version = expected_version + 1
            cur = conn.execute(
                "UPDATE assets SET title = ?, description = ?, subject = ?, body = ?, language = ?, tags = ?, "
                "visibility = ?, team_id = ?, approval_status = ?, version = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = ? AND version = ? AND deleted_at IS NULL",
                (draft.title, draft.description, draft.subject, draft.body, draft.language, ",".join(draft.tags),
                 draft.visibility, draft.team_id, _approval_for(actor, draft.visibility), new_version,
                 asset_id, expected_version),
            )  # fmt: skip
            if cur.rowcount != 1:  # compare-and-swap lost: someone saved first
                raise Conflict("This item was changed by someone else. Reload it and re-apply your edit.")
            _snapshot(conn, asset_id, new_version, draft, actor.id)
            audit.record(conn, actor, action, "asset", asset_id, note)
        return new_version

    # ---- delete -----------------------------------------------------------------------------
    def delete(self, actor: Actor, asset_id: int) -> None:
        """Soft delete: the row and its history stay in the database for recovery and audit."""
        with self._db.connection() as conn:
            asset = self._load(conn, actor, asset_id)
            if asset is None:
                raise NotFound("Item not found.")
            if not policy.can_delete(actor, asset):
                raise PermissionDenied("You don't have permission to delete this item.")
            conn.execute("UPDATE assets SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (asset_id,))
            audit.record(conn, actor, "delete", "asset", asset_id, asset.title)

    # ---- approvals --------------------------------------------------------------------------
    def pending_approvals(self, actor: Actor) -> list[Asset]:
        if not actor.is_admin:
            raise PermissionDenied("Only administrators can review submissions.")
        sql = f"{_BASE} WHERE a.deleted_at IS NULL AND a.approval_status = 'pending' ORDER BY a.updated_at"  # noqa: S608
        with self._db.connection() as conn:
            return [Asset.from_row(r) for r in conn.execute(sql).fetchall()]

    def decide(self, actor: Actor, asset_id: int, *, approve: bool) -> None:
        if not actor.is_admin:
            raise PermissionDenied("Only administrators can review submissions.")
        status = "approved" if approve else "rejected"
        with self._db.connection() as conn:
            cur = conn.execute(
                "UPDATE assets SET approval_status = ? WHERE id = ? AND approval_status = 'pending' "
                "AND deleted_at IS NULL",
                (status, asset_id),
            )
            if cur.rowcount != 1:
                raise NotFound("That submission is no longer pending.")
            audit.record(conn, actor, "approve" if approve else "reject", "asset", asset_id)

    # ---- internals --------------------------------------------------------------------------
    @staticmethod
    def _load(conn: sqlite3.Connection, actor: Actor, asset_id: int) -> Asset | None:
        row = conn.execute(f"{_BASE} WHERE a.id = ? AND a.deleted_at IS NULL", (asset_id,)).fetchone()  # noqa: S608
        asset = Asset.from_row(row) if row else None
        return asset if asset and policy.can_view(actor, asset) else None
