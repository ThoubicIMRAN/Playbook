"""Composition root: builds the services once per process."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import streamlit as st

from .assets import AssetService
from .audit import AuditService
from .auth import AuthService
from .config import Settings
from .db import Database
from .directory import DirectoryService
from .logging_setup import configure_logging
from .security import ThrottleRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppContext:
    settings: Settings
    db: Database
    auth: AuthService
    directory: DirectoryService
    assets: AssetService
    audit: AuditService


@st.cache_resource(show_spinner=False)
def get_context(env_file: str | None = None) -> AppContext:
    """Create the services once. Raises ``ConfigError`` for unusable settings."""
    settings = Settings.from_env(Path(env_file) if env_file else None)
    configure_logging(settings.log_level, settings.log_format)
    db = Database(settings.db_path, busy_timeout_ms=settings.db_busy_timeout_ms, journal_mode=settings.db_journal_mode)
    directory = DirectoryService(db)
    if settings.admin_password and directory.bootstrap_admin(settings.admin_username, settings.admin_password):
        logger.info("Created initial administrator %r from environment", settings.admin_username)
    throttles = ThrottleRegistry(settings.login_max_attempts, settings.login_lockout_seconds)
    return AppContext(
        settings, db, AuthService(db, directory, throttles), directory, AssetService(db), AuditService(db)
    )
