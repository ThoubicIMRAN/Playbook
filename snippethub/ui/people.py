"""Teams, users, approvals, audit log and account pages."""

from __future__ import annotations

import streamlit as st

from .. import policy
from ..context import AppContext
from ..models import KIND_LABELS
from ..policy import TEAM_ROLES, Actor
from . import state
from .text import plain


def teams_page(ctx: AppContext, actor: Actor) -> None:
    st.title("👥 Teams")
    if actor.is_admin:
        with st.expander("➕ Create team"), st.form("create_team", clear_on_submit=True):
            name = st.text_input("Team name *")
            description = st.text_input("Description")
            if st.form_submit_button("Create team"):
                state.run_action(
                    lambda: ctx.directory.create_team(actor, name, description),
                    f"Created team “{plain(name)}”.",
                )
                st.rerun()

    teams = ctx.directory.list_teams(actor)
    if not teams:
        st.info("You are not a member of any team yet. Ask an administrator to add you.")
        return

    for team in teams:
        role = team.my_role or "administrator"
        with st.expander(f"👥 {plain(team.name)}  ·  your role: {role}"):
            if team.description:
                st.text(team.description)
            for member in ctx.directory.members(actor, team.id):
                left, right = st.columns([4, 1])
                left.markdown(f"**{plain(member.display_name)}** (`{member.username}`) · {member.role}")
                if policy.can_manage_team(actor, team.id) and right.button(
                    "Remove", key=f"rm_{team.id}_{member.user_id}"
                ):
                    state.run_action(
                        lambda m=member, t=team: ctx.directory.remove_member(actor, t.id, m.user_id),
                        "Member removed.",
                    )
                    st.rerun()
            if policy.can_manage_team(actor, team.id):
                candidates = {
                    f"{u.display_name} ({u.username})": u.user_id for u in ctx.directory.assignable_users(actor)
                }
                with st.form(f"add_member_{team.id}"):
                    who = st.selectbox("Add or change member", list(candidates), key=f"who_{team.id}")
                    new_role = st.selectbox(
                        "Role",
                        TEAM_ROLES,
                        index=1,
                        key=f"role_{team.id}",
                        help="viewer: read · editor: read & edit · owner: also manage members & delete",
                    )
                    if st.form_submit_button("Save member"):
                        state.run_action(
                            lambda t=team, c=candidates, w=who, r=new_role: ctx.directory.set_member(
                                actor, t.id, c[w], r
                            ),
                            "Membership saved.",
                        )
                        st.rerun()


def users_page(ctx: AppContext, actor: Actor) -> None:
    st.title("🧑‍💼 Users")
    with st.expander("➕ Create user"), st.form("create_user", clear_on_submit=True):
        username = st.text_input("Username *")
        display_name = st.text_input("Display name *")
        password = st.text_input("Initial password * (12+ characters)", type="password")
        role = st.selectbox("Role", ["member", "admin"])
        if st.form_submit_button("Create user"):
            state.run_action(lambda: ctx.directory.create_user(actor, username, display_name, password, role),
                             f"Created user “{username}”.")  # fmt: skip
            st.rerun()

    users = ctx.directory.list_users(actor)
    st.dataframe(
        [{"username": u.username, "name": u.display_name, "role": u.role,
          "status": "active" if u.is_active else "deactivated", "created": u.created_at} for u in users],
        hide_index=True, use_container_width=True,
    )  # fmt: skip

    st.subheader("Manage a user")
    chosen = st.selectbox("User", users, format_func=lambda u: f"{u.display_name} ({u.username})")
    left, middle, right = st.columns(3)
    if chosen.is_active:
        if left.button("Deactivate", key="deactivate"):
            state.run_action(
                lambda: ctx.directory.set_active(actor, chosen.id, False), f"Deactivated {chosen.username}."
            )
            st.rerun()
    elif left.button("Reactivate", key="reactivate"):
        state.run_action(lambda: ctx.directory.set_active(actor, chosen.id, True), f"Reactivated {chosen.username}.")
        st.rerun()
    new_role = "member" if chosen.role == "admin" else "admin"
    if middle.button(f"Make {new_role}", key="toggle_role"):
        state.run_action(
            lambda: ctx.directory.set_role(actor, chosen.id, new_role),
            f"{chosen.username} is now {new_role}.",
        )
        st.rerun()
    with right.popover("Reset password"):
        new_password = st.text_input("New password (12+)", type="password", key="reset_pw")
        if st.button("Set password", key="do_reset"):
            state.run_action(lambda: ctx.directory.reset_password(actor, chosen.id, new_password), "Password reset.")
            st.rerun()


def approvals_page(ctx: AppContext, actor: Actor) -> None:
    st.title("✅ Approvals")
    pending = ctx.assets.pending_approvals(actor)
    if not pending:
        st.info("📭 Nothing is waiting for review.")
        return
    st.caption(f"{len(pending)} submission(s) waiting")
    for asset in pending:
        with st.expander(f"{KIND_LABELS[asset.kind]}  {plain(asset.title)}  ·  from {plain(asset.owner_name)}"):
            if asset.description:
                st.text(asset.description)
            if asset.kind == "email":
                st.code(asset.subject, language="text")
            st.code(asset.body, language=asset.language if asset.kind == "code" else "markdown")
            approve, reject = st.columns(2)
            if approve.button("✅ Approve", key=f"approve_{asset.id}", type="primary", use_container_width=True):
                state.run_action(
                    lambda a=asset: ctx.assets.decide(actor, a.id, approve=True),
                    f"Approved “{plain(asset.title)}”.",
                )
                st.rerun()
            if reject.button("❌ Reject", key=f"reject_{asset.id}", use_container_width=True):
                state.run_action(
                    lambda a=asset: ctx.assets.decide(actor, a.id, approve=False),
                    f"Rejected “{plain(asset.title)}”.",
                )
                st.rerun()


def audit_page(ctx: AppContext, actor: Actor) -> None:
    st.title("📜 Audit log")
    action = st.text_input("Filter by action", placeholder="e.g. login_failed, approve, delete")
    entries = ctx.audit.recent(actor, action=action.strip())
    # st.dataframe renders cells as plain text, so hostile values (e.g. usernames) can't inject markup.
    st.dataframe(
        [{"time (UTC)": e.ts, "who": e.actor_name, "action": e.action, "entity": e.entity,
          "id": e.entity_id, "detail": e.detail} for e in entries],
        hide_index=True, use_container_width=True,
    )  # fmt: skip


def account_page(ctx: AppContext, actor: Actor) -> None:
    st.title("👤 Account")
    st.markdown(f"**{plain(actor.display_name)}** (`{actor.username}`) · {actor.role}")
    with st.form("change_password", clear_on_submit=True):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password (12+ characters)", type="password")
        confirm = st.text_input("Confirm new password", type="password")
        if st.form_submit_button("Change password"):
            if new != confirm:
                st.error("The new passwords do not match.")
            else:
                outcome = ctx.auth.change_password(actor, current, new)
                (st.success if outcome.ok else st.error)("Password changed." if outcome.ok else outcome.message)
