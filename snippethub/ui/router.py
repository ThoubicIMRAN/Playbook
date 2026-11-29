"""Login gate, role-aware sidebar navigation and page dispatch."""

from __future__ import annotations

from collections.abc import Callable

import streamlit as st

from ..context import AppContext
from ..policy import Actor
from . import library, login, people, state
from .text import plain

Page = Callable[[AppContext, Actor], None]


def _pages_for(actor: Actor) -> dict[str, Page]:
    pages: dict[str, Page] = {
        state.PAGE_LIBRARY: library.library_page,
        state.PAGE_EDITOR: library.editor_page,
        state.PAGE_TEAMS: people.teams_page,
    }
    if actor.is_admin:
        pages[state.PAGE_APPROVALS] = people.approvals_page
        pages[state.PAGE_USERS] = people.users_page
        pages[state.PAGE_AUDIT] = people.audit_page
    pages[state.PAGE_ACCOUNT] = people.account_page
    return pages


def _on_nav_change() -> None:
    if st.session_state.get(state.NAV) != state.PAGE_EDITOR:
        state.clear_edit()  # leaving the editor abandons an in-progress edit
    st.session_state.pop(state.CONFIRM_DELETE_ID, None)


def _sidebar(pages: dict[str, Page], actor: Actor) -> str:
    pending = st.session_state.pop(state.PENDING_NAV, None)  # must be applied before the radio exists
    if pending in pages:
        st.session_state[state.NAV] = pending
    if st.session_state.get(state.NAV) not in pages:
        st.session_state[state.NAV] = state.PAGE_LIBRARY
    with st.sidebar:
        st.title("📚 Snippet Hub")
        st.caption(f"{plain(actor.display_name)} · {actor.role}")
        st.divider()
        page = st.radio("Navigation", list(pages), key=state.NAV, on_change=_on_nav_change)
        st.divider()
        if st.button("🚪 Log out", use_container_width=True):
            state.sign_out()
            st.rerun()
    return page


def run(ctx: AppContext) -> None:
    user_id = state.current_user_id(ctx.settings.session_duration)
    if user_id is None:
        login.render(ctx)
        return
    # Load role + memberships fresh on every run so revocations apply immediately.
    actor = ctx.directory.load_actor(user_id)
    if actor is None:
        state.sign_out("Your account is no longer active.")
        st.rerun()
    pages = _pages_for(actor)
    page = _sidebar(pages, actor)
    state.render_flash()
    pages[page](ctx, actor)
