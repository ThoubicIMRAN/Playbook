"""Append-only audit trail. Entries are written in the same transaction as the change they describe."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .db import Database
from .errors import PermissionDenied
from .policy import Actor


def record(
    conn: sqlite3.Connection,
    actor: Actor | None,
    action: str,
    entity: str,
    entity_id: int | None = None,
    detail: str = "",
    *,
    actor_name: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log (actor_id, actor_name, action, entity, entity_id, detail) VALUES (?, ?, ?, ?, ?, ?)",
        (actor.id if actor else None, actor_name or (actor.username if actor else "system"),
         action, entity, entity_id, detail[:500]),
    )  # fmt: skip


@dataclass(frozen=True)
class AuditEntry:
    id: int
    ts: str
    actor_name: str
    action: str
    entity: str
    entity_id: int | None
    detail: str


class AuditService:
    def __init__(self, db: Database) -> None:
        self._db = db

    def recent(self, actor: Actor, *, limit: int = 200, action: str = "") -> list[AuditEntry]:
        if not actor.is_admin:
            raise PermissionDenied("Only administrators can read the audit log.")
        sql = "SELECT id, ts, actor_name, action, entity, entity_id, detail FROM audit_log"
        params: list = []
        if action:
            sql += " WHERE action = ?"
            params.append(action)
        with self._db.connection() as conn:
            rows = conn.execute(f"{sql} ORDER BY id DESC LIMIT ?", [*params, limit]).fetchall()
        return [AuditEntry(**dict(r)) for r in rows]
