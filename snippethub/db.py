"""SQLite access: connection lifecycle, pragmas and schema."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

logger = logging.getLogger(__name__)

_JOURNAL_MODES = frozenset({"DELETE", "WAL", "TRUNCATE", "PERSIST", "MEMORY", "OFF"})

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS team_members (
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('viewer', 'editor', 'owner')),
    PRIMARY KEY (team_id, user_id)
);
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('code', 'prompt', 'email', 'text')),
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'plaintext',
    tags TEXT NOT NULL DEFAULT '',
    visibility TEXT NOT NULL CHECK (visibility IN ('private', 'team', 'org')),
    team_id INTEGER REFERENCES teams(id),
    owner_id INTEGER NOT NULL REFERENCES users(id),
    approval_status TEXT NOT NULL DEFAULT 'none'
        CHECK (approval_status IN ('none', 'pending', 'approved', 'rejected')),
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    deleted_at TEXT,
    CHECK ((visibility = 'team') = (team_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS asset_versions (
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    language TEXT NOT NULL,
    tags TEXT NOT NULL,
    edited_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (asset_id, version)
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor_id INTEGER,
    actor_name TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id INTEGER,
    detail TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_assets_visibility ON assets (visibility, approval_status) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_assets_owner ON assets (owner_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_assets_team ON assets (team_id) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (ts DESC);
"""


class Database:
    """Thin wrapper that hands out short-lived, correctly configured connections."""

    def __init__(self, path: Path | str, *, busy_timeout_ms: int = 5000, journal_mode: str = "WAL"):
        self.path = Path(path)
        self.busy_timeout_ms = int(busy_timeout_ms)
        journal_mode = journal_mode.upper()
        if journal_mode not in _JOURNAL_MODES:  # value is interpolated into a PRAGMA
            raise ValueError(f"Unsupported journal mode: {journal_mode!r}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialise(journal_mode)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection inside a transaction.

        Commits on success, rolls back on any exception, and always closes.
        Foreign keys are enforced (SQLite leaves them off by default).
        """
        conn = sqlite3.connect(self.path, timeout=self.busy_timeout_ms / 1000)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialise(self, journal_mode: str) -> None:
        with self.connection() as conn:
            effective = conn.execute(f"PRAGMA journal_mode = {journal_mode}").fetchone()[0]
            if effective.upper() != journal_mode.upper():
                logger.warning("Requested journal_mode=%s but SQLite is using %s", journal_mode, effective)
            conn.executescript(_SCHEMA)
        logger.info("Database ready at %s (journal_mode=%s)", self.path, effective)
