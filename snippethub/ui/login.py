"""Login screen."""

from __future__ import annotations

import streamlit as st

from ..context import AppContext
from . import state


def render(ctx: AppContext) -> None:
    _, centre, _ = st.columns([1, 2, 1])
    with centre:
        st.title("📚 Snippet Hub")
        st.caption("Shared snippets, prompts and templates")
        state.render_flash()
        if not ctx.auth.has_users:
            st.error(
                "No accounts exist yet. An administrator must set HUB_ADMIN_PASSWORD "
                "(12+ characters) in the server environment and restart the app."
            )
            return
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Log in", use_container_width=True)
        if not submitted:
            return
        outcome = ctx.auth.login(username, password)
        if outcome.ok:
            state.sign_in(outcome.user_id)
            st.rerun()
        st.error(outcome.message)
