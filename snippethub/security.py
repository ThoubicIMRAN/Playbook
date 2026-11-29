"""Password hashing, key derivation and login throttling (no Streamlit imports)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil

_SCHEME = "scrypt"
_N, _R, _P = 2**14, 8, 1
LOCKED_HASH = "!"  # placeholder meaning "no password can match this row"


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * n * r)


def hash_password(password: str) -> str:
    """Return ``scrypt$N$r$p$salt$hash`` with a fresh random salt."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    return "$".join([_SCHEME, str(_N), str(_R), str(_P), _b64(salt), _b64(digest)])


@dataclass(frozen=True)
class PasswordCheck:
    valid: bool
    needs_rehash: bool = False


def verify_password(password: str, stored: str | None) -> PasswordCheck:
    """Check ``password`` against a stored hash in the current or the legacy format.

    The legacy format (``salt$sha256hex``, written by v1.0) still verifies so
    existing databases keep working, and is flagged for upgrade on next login.
    """
    if not stored or stored == LOCKED_HASH:
        return PasswordCheck(False)
    parts = stored.split("$")
    try:
        if parts[0] == _SCHEME and len(parts) == 6:
            n, r, p = (int(x) for x in parts[1:4])
            salt, expected = base64.b64decode(parts[4]), base64.b64decode(parts[5])
            ok = hmac.compare_digest(_scrypt(password, salt, n, r, p), expected)
            return PasswordCheck(ok, needs_rehash=ok and (n, r, p) != (_N, _R, _P))
        if len(parts) == 2 and all(parts):
            legacy = hashlib.sha256((parts[0] + password).encode()).hexdigest()
            ok = hmac.compare_digest(legacy, parts[1])
            return PasswordCheck(ok, needs_rehash=ok)
    except (ValueError, TypeError):
        pass
    return PasswordCheck(False)


def is_usable_hash(stored: str | None) -> bool:
    """True if ``stored`` looks like a hash we could ever verify against."""
    if not stored or stored == LOCKED_HASH:
        return False
    parts = stored.split("$")
    return (parts[0] == _SCHEME and len(parts) == 6) or (len(parts) == 2 and all(parts))


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def derive_fernet_key(secret: str) -> bytes:
    """Derive a Fernet key from ``secret``.

    This is SHA-256 rather than a slow KDF *on purpose*: it must stay
    byte-for-byte compatible with v1.0 so existing ``.enc`` backups still
    decrypt. It is only sound for a high-entropy secret, which is why
    ``Settings`` enforces a minimum length on SNIPO_ENCRYPTION_SALT.
    """
    return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())


class LoginThrottle:
    """Process-wide brute-force brake: lock out after N failures, back off on repeats.

    Streamlit gives us no reliable client IP, so this is deliberately global.
    That suits a single-owner app; it would need per-client keys for multi-user use.
    """

    MAX_LOCKOUT_SECONDS = 15 * 60

    def __init__(
        self,
        max_attempts: int,
        lockout_seconds: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._base_lockout = lockout_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = 0
        self._strikes = 0
        self._locked_until = 0.0

    def retry_after(self) -> int:
        """Seconds until another attempt is allowed (0 when not locked)."""
        with self._lock:
            return max(0, ceil(self._locked_until - self._clock()))

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._failures >= self._max_attempts:
                seconds = min(self._base_lockout * 2**self._strikes, self.MAX_LOCKOUT_SECONDS)
                self._locked_until = self._clock() + seconds
                self._strikes += 1
                self._failures = 0

    def reset(self) -> None:
        with self._lock:
            self._failures = self._strikes = 0
            self._locked_until = 0.0


class ThrottleRegistry:
    """One :class:`LoginThrottle` per key (the username), so one user's lockout can't lock out others.

    Bounded so an attacker spraying random usernames can't grow memory without limit.
    """

    MAX_KEYS = 10_000

    def __init__(self, max_attempts: int, lockout_seconds: int) -> None:
        self._max_attempts = max_attempts
        self._lockout_seconds = lockout_seconds
        self._lock = threading.Lock()
        self._throttles: dict[str, LoginThrottle] = {}

    def for_key(self, key: str) -> LoginThrottle:
        with self._lock:
            if key not in self._throttles:
                if len(self._throttles) >= self.MAX_KEYS:
                    self._throttles = {k: t for k, t in self._throttles.items() if t.retry_after() > 0}
                self._throttles[key] = LoginThrottle(self._max_attempts, self._lockout_seconds)
            return self._throttles[key]
