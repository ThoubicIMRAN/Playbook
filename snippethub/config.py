"""Application configuration, read once from the environment."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

MIN_PASSWORD_LENGTH = 12
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,64}$")
JOURNAL_MODES = frozenset({"DELETE", "WAL", "TRUNCATE", "PERSIST", "MEMORY", "OFF"})
LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})
LOG_FORMATS = frozenset({"TEXT", "JSON"})

_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})
_DURATION = re.compile(r"^(\d+)\s*([mhd]?)$", re.IGNORECASE)
_DURATION_UNITS = {"m": "minutes", "h": "hours", "d": "days", "": "hours"}


class ConfigError(ValueError):
    """An environment variable holds a value the application cannot use."""


def _text(env: Mapping[str, str], name: str) -> str | None:
    value = env.get(name)
    return value if value and value.strip() else None


def _get_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _text(env, name)
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _get_int(env: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    raw = _text(env, name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from None
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {value}")
    return value


def _get_choice(env: Mapping[str, str], name: str, default: str, choices: frozenset[str]) -> str:
    raw = _text(env, name)
    value = (raw or default).strip().upper()
    if value not in choices:
        raise ConfigError(f"{name} must be one of {sorted(choices)}, got {raw!r}")
    return value


def _get_duration(env: Mapping[str, str], name: str, default: timedelta) -> timedelta:
    """Parse '168h', '30m', '7d' (a bare number means hours)."""
    raw = _text(env, name)
    if raw is None:
        return default
    match = _DURATION.match(raw.strip())
    if not match or int(match.group(1)) == 0:
        raise ConfigError(f"{name} must look like '168h', '30m' or '7d', got {raw!r}")
    return timedelta(**{_DURATION_UNITS[match.group(2).lower()]: int(match.group(1))})


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings. Secrets are excluded from ``repr``."""

    admin_username: str = "admin"
    admin_password: str | None = field(default=None, repr=False)
    db_path: Path = Path("hub.db")
    db_busy_timeout_ms: int = 5000
    db_journal_mode: str = "WAL"
    log_level: str = "INFO"
    log_format: str = "TEXT"
    session_duration: timedelta = timedelta(hours=8)
    login_max_attempts: int = 5
    login_lockout_seconds: int = 60

    @classmethod
    def from_env(cls, env_file: Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
        """Build settings from ``environ`` (default: ``os.environ``); real env vars beat ``.env``."""
        if environ is None:
            if env_file is not None and Path(env_file).is_file():
                load_dotenv(env_file, override=False)
            environ = os.environ

        username = _text(environ, "HUB_ADMIN_USERNAME") or "admin"
        if not USERNAME_PATTERN.match(username):
            raise ConfigError("HUB_ADMIN_USERNAME must be 3-64 characters: letters, digits, . _ -")
        password = _text(environ, "HUB_ADMIN_PASSWORD")
        if password is not None and len(password) < MIN_PASSWORD_LENGTH:
            raise ConfigError(f"HUB_ADMIN_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters")

        return cls(
            admin_username=username,
            admin_password=password,
            db_path=Path(_text(environ, "HUB_DB_PATH") or "hub.db"),
            db_busy_timeout_ms=_get_int(environ, "HUB_DB_BUSY_TIMEOUT", 5000, minimum=0),
            db_journal_mode=_get_choice(environ, "HUB_DB_JOURNAL", "WAL", JOURNAL_MODES),
            log_level=_get_choice(environ, "HUB_LOG_LEVEL", "INFO", LOG_LEVELS),
            log_format=_get_choice(environ, "HUB_LOG_FORMAT", "TEXT", LOG_FORMATS),
            session_duration=_get_duration(environ, "HUB_SESSION_DURATION", timedelta(hours=8)),
            login_max_attempts=_get_int(environ, "HUB_LOGIN_MAX_ATTEMPTS", 5, minimum=1),
            login_lockout_seconds=_get_int(environ, "HUB_LOGIN_LOCKOUT_SECONDS", 60, minimum=1),
        )
