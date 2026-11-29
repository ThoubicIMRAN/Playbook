"""Session-state helpers: keys, sign-in state, flash messages and navigation."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta

import streamlit as st

from ..errors import HubError

USER_ID = "auth_user_id"
SIGNED_IN_AT = "auth_signed_in_at"
NAV = "nav"
PENDING_NAV = "pending_nav"
EDIT_ID = "edit_asset_id"
EDIT_VERSION = "edit_asset_version"
CONFIRM_DELETE_ID = "confirm_delete_id"
FLASH = "flash"

PAGE_LIBRARY = "📚 Library"
PAGE_EDITOR = "➕ New / Edit"
PAGE_TEAMS = "👥 Teams"
PAGE_APPROVALS = "✅ Approvals"
PAGE_USERS = "🧑‍💼 Users"
PAGE_AUDIT = "📜 Audit log"
PAGE_ACCOUNT = "👤 Account"

_FLASH = {"success": st.success, "error": st.error, "warning": st.warning, "info": st.info}


def current_user_id(session_duration: timedelta) -> int | None:
    user_id = st.session_state.get(USER_ID)
    if user_id is None:
        return None
    if time.time() - st.session_state.get(SIGNED_IN_AT, 0) > session_duration.total_seconds():
        sign_out("Your session expired. Please log in again.")
        return None
    return user_id


def sign_in(user_id: int) -> None:
    st.session_state[USER_ID] = user_id
    st.session_state[SIGNED_IN_AT] = time.time()


def sign_out(notice: str | None = None) -> None:
    st.session_state.clear()
    if notice:
        flash("warning", notice)


def flash(kind: str, message: str) -> None:
    """Queue a message for the next render (survives ``st.rerun``)."""
    st.session_state.setdefault(FLASH, []).append((kind, message))


def render_flash() -> None:
    for kind, message in st.session_state.pop(FLASH, []):
        _FLASH.get(kind, st.info)(message)


def go_to(page: str) -> None:
    st.session_state[PENDING_NAV] = page


def clear_edit() -> None:
    st.session_state.pop(EDIT_ID, None)
    st.session_state.pop(EDIT_VERSION, None)


def run_action(action: Callable[[], object], success: str) -> bool:
    """Run a service call, flashing a success or error message. The caller reruns."""
    try:
        action()
    except HubError as exc:
        flash("error", str(exc))
        return False
    flash("success", success)
    return True
