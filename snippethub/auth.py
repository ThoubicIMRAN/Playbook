"""Authentication for local accounts."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import cache

from . import audit
from .config import MIN_PASSWORD_LENGTH
from .db import Database
from .directory import DirectoryService
from .policy import Actor
from .security import ThrottleRegistry, hash_password, verify_password

logger = logging.getLogger(__name__)
GENERIC_FAILURE = "Invalid username or password."


@cache
def _dummy_hash() -> str:
    return hash_password("timing-equaliser")


@dataclass(frozen=True)
class AuthOutcome:
    ok: bool
    message: str = ""
    user_id: int | None = None


class AuthService:
    def __init__(self, db: Database, directory: DirectoryService, throttles: ThrottleRegistry) -> None:
        self._db = db
        self._directory = directory
        self._throttles = throttles

    @property
    def has_users(self) -> bool:
        return self._directory.user_count() > 0

    def login(self, username: str, password: str) -> AuthOutcome:
        username = username.strip()
        throttle = self._throttles.for_key(username.lower())
        if wait := throttle.retry_after():
            return AuthOutcome(False, f"Too many failed attempts. Try again in {wait}s.")

        row = self._directory.credentials(username)
        active = bool(row and row["is_active"])
        # Always run one scrypt verification so unknown users, deactivated users and wrong
        # passwords take the same time (no account enumeration via timing).
        check = verify_password(password, row["password_hash"] if active else _dummy_hash())
        if not (active and check.valid):
            throttle.record_failure()
            logger.warning("Failed login for %r", username[:64])
            with self._db.connection() as conn:
                audit.record(conn, None, "login_failed", "user", None, actor_name=username[:64] or "(blank)")
            return AuthOutcome(False, GENERIC_FAILURE)

        throttle.reset()
        with self._db.connection() as conn:
            if check.needs_rehash:
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
            audit.record(conn, None, "login", "user", row["id"], actor_name=row["username"])
        return AuthOutcome(True, user_id=row["id"])

    def change_password(self, actor: Actor, current: str, new: str) -> AuthOutcome:
        if len(new) < MIN_PASSWORD_LENGTH:
            return AuthOutcome(False, f"New password must be at least {MIN_PASSWORD_LENGTH} characters.")
        with self._db.connection() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (actor.id,)).fetchone()
            if not (row and verify_password(current, row["password_hash"]).valid):
                return AuthOutcome(False, "Current password is incorrect.")
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new), actor.id))
            audit.record(conn, actor, "change_password", "user", actor.id)
        return AuthOutcome(True)
