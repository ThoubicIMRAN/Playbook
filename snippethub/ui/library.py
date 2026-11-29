"""Library (browse / use) and editor pages."""

from __future__ import annotations

import streamlit as st

from .. import policy
from ..context import AppContext
from ..errors import Conflict, HubError, ValidationError
from ..models import KIND_LABELS, LANGUAGES, VISIBILITIES, VISIBILITY_LABELS, Asset, AssetDraft
from ..policy import Actor
from ..templating import extract_variables, render
from . import state
from .text import plain

_KIND_BY_LABEL = {label: kind for kind, label in KIND_LABELS.items()}


def _badge(asset: Asset) -> str:
    label = VISIBILITY_LABELS[asset.visibility]
    if asset.visibility == "team" and asset.team_name:
        label += f" {plain(asset.team_name)}"
    if asset.approval_status in ("pending", "rejected"):
        label += " · ⏳ awaiting approval" if asset.approval_status == "pending" else " · ❌ rejected"
    return label


def _start_edit(asset_id: int, version: int) -> None:
    st.session_state[state.EDIT_ID] = asset_id
    st.session_state[state.EDIT_VERSION] = version
    state.go_to(state.PAGE_EDITOR)


def _ask_delete(asset_id: int) -> None:
    st.session_state[state.CONFIRM_DELETE_ID] = asset_id


def _cancel_delete() -> None:
    st.session_state.pop(state.CONFIRM_DELETE_ID, None)


def _render_content(asset: Asset) -> None:
    """Show the item; templates (non-code) get live fill-in fields for their ``{{variables}}``."""
    values: dict[str, str] = {}
    if asset.kind != "code":
        variables = extract_variables(asset.subject, asset.body)
        if variables:
            st.markdown("**Fill in the variables:**")
            cols = st.columns(min(len(variables), 3))
            for i, name in enumerate(variables):
                values[name] = cols[i % len(cols)].text_input(name, key=f"var_{asset.id}_{name}")
            unfilled = [n for n in variables if not values[n].strip()]
            if unfilled:
                st.caption(f"{len(unfilled)} variable(s) still empty: {', '.join(unfilled)}")
    if asset.kind == "email":
        st.markdown("**Subject**")
        st.code(render(asset.subject, values, strict=False), language="text")
    body = render(asset.body, values, strict=False) if asset.kind != "code" else asset.body
    st.code(body, language=asset.language if asset.kind == "code" else "markdown")


def _render_history(ctx: AppContext, actor: Actor, asset: Asset) -> None:
    for version in ctx.assets.history(actor, asset.id):
        left, right = st.columns([4, 1])
        label = "current" if version.version == asset.version else f"v{version.version}"
        who, when, title = plain(version.edited_by), version.created_at, plain(version.title)
        left.markdown(f"**v{version.version}** ({label}) · {who} · {when} UTC · {title}")
        restorable = version.version != asset.version and policy.can_edit(actor, asset)
        if restorable and right.button("Restore", key=f"restore_{asset.id}_{version.version}"):
            state.run_action(
                lambda v=version.version, a=asset: ctx.assets.restore_version(
                    actor, a.id, v, expected_version=a.version
                ),
                f"Restored v{version.version} as a new version.",
            )
            st.rerun()


def library_page(ctx: AppContext, actor: Actor) -> None:
    st.title("📚 Library")
    teams = ctx.directory.list_teams(actor)
    scopes: dict[str, str | int] = {"All": "all", "Mine": "mine", "Organisation": "org"}
    scopes.update({f"👥 {t.name}": t.id for t in teams})

    c_query, c_kind, c_scope, c_tag = st.columns([3, 1.4, 1.6, 1.2])
    query = c_query.text_input("🔍 Search", placeholder="Title, description or content")
    kind_label = c_kind.selectbox("Type", ["All", *KIND_LABELS.values()])
    scope_label = c_scope.selectbox("Scope", list(scopes))
    tag = c_tag.text_input("Tag")

    assets = ctx.assets.search(
        actor, query=query, kind=_KIND_BY_LABEL.get(kind_label, ""), scope=scopes[scope_label], tag=tag
    )
    if not assets:
        st.info("📭 Nothing here yet. Create something from **➕ New / Edit**.")
        return
    st.caption(f"{len(assets)} item(s)")

    confirming = st.session_state.get(state.CONFIRM_DELETE_ID)
    for asset in assets:
        with st.expander(f"{KIND_LABELS[asset.kind]}  {plain(asset.title)}  ·  {_badge(asset)}"):
            body, actions = st.columns([4, 1])
            with body:
                if asset.description:
                    st.text(asset.description)
                if asset.tags:
                    st.markdown(" ".join(f"`{t}`" for t in asset.tags))
                _render_content(asset)
                st.caption(f"By {plain(asset.owner_name)} · v{asset.version} · updated {asset.updated_at} UTC")
                if st.toggle("🕘 Show history", key=f"hist_{asset.id}"):
                    _render_history(ctx, actor, asset)
            with actions:
                if policy.can_edit(actor, asset):
                    st.button("✏️ Edit", key=f"edit_{asset.id}", on_click=_start_edit,
                              args=(asset.id, asset.version), use_container_width=True)  # fmt: skip
                if policy.can_delete(actor, asset):
                    if confirming == asset.id:
                        st.warning("Delete this item?")
                        if st.button(
                            "Yes, delete", key=f"confirm_{asset.id}", type="primary", use_container_width=True
                        ):
                            _cancel_delete()
                            state.run_action(
                                lambda a=asset: ctx.assets.delete(actor, a.id),
                                f"Deleted “{plain(asset.title)}”.",
                            )
                            st.rerun()
                        st.button(
                            "Cancel",
                            key=f"cancel_{asset.id}",
                            on_click=_cancel_delete,
                            use_container_width=True,
                        )
                    else:
                        st.button("🗑️ Delete", key=f"delete_{asset.id}", on_click=_ask_delete,
                                  args=(asset.id,), use_container_width=True)  # fmt: skip


def editor_page(ctx: AppContext, actor: Actor) -> None:
    edit_id = st.session_state.get(state.EDIT_ID)
    existing = ctx.assets.get(actor, edit_id) if edit_id is not None else None
    if edit_id is not None and (existing is None or not policy.can_edit(actor, existing)):
        state.clear_edit()
        state.flash("error", "That item no longer exists or you can't edit it.")
        state.go_to(state.PAGE_LIBRARY)
        st.rerun()

    st.title("✏️ Edit item" if existing else "➕ New item")
    if existing:
        kind = existing.kind
        st.caption(f"Type: {KIND_LABELS[kind]} (fixed after creation)")
    else:
        kind = _KIND_BY_LABEL[st.selectbox("Type", list(KIND_LABELS.values()), key="new_kind")]

    publishable = {t.name: t.id for t in ctx.directory.list_teams(actor) if policy.can_publish_to_team(actor, t.id)}
    visibilities = [v for v in VISIBILITIES if v != "team" or publishable]

    with st.form("asset_form"):
        title = st.text_input("Title *", value=existing.title if existing else "")
        description = st.text_area("Description", value=existing.description if existing else "", height=80)
        subject = st.text_input("Email subject", value=existing.subject if existing else "") if kind == "email" else ""
        language = "plaintext"
        if kind == "code":
            default = existing.language if existing and existing.language in LANGUAGES else LANGUAGES[0]
            language = st.selectbox("Language *", LANGUAGES, index=LANGUAGES.index(default))
        body = st.text_area("Content *", value=existing.body if existing else "", height=280)
        if kind != "code":
            st.caption("Use `{{variable}}` placeholders; people fill them in when they use the item.")
        tags = st.text_input("Tags", value=", ".join(existing.tags) if existing else "", placeholder="comma, separated")
        vis_default = visibilities.index(existing.visibility) if existing and existing.visibility in visibilities else 0
        visibility = st.selectbox("Who can see this?", visibilities, index=vis_default,
                                  format_func=VISIBILITY_LABELS.get)  # fmt: skip
        team_names = list(publishable)
        team_default = team_names.index(existing.team_name) if existing and existing.team_name in team_names else 0
        team = (
            st.selectbox("Team (used when visibility is Team)", team_names, index=team_default) if team_names else None
        )
        if not actor.is_admin:
            st.caption("🏢 Organisation-wide items are published after an administrator approves them.")
        save_col, cancel_col = st.columns(2)
        saved = save_col.form_submit_button("💾 Save", type="primary", use_container_width=True)
        cancelled = bool(existing) and cancel_col.form_submit_button("Cancel", use_container_width=True)

    if cancelled:
        state.clear_edit()
        state.go_to(state.PAGE_LIBRARY)
        st.rerun()
    if not saved:
        return

    try:
        draft = AssetDraft.create(
            kind=kind, title=title, body=body, description=description, subject=subject, language=language,
            tags=tags, visibility=visibility, team_id=publishable.get(team) if visibility == "team" else None,
        )  # fmt: skip
        if existing:
            ctx.assets.update(actor, existing.id, draft, expected_version=st.session_state[state.EDIT_VERSION])
        else:
            ctx.assets.create(actor, draft)
    except Conflict as exc:
        st.error(str(exc))
        return
    except (ValidationError, HubError) as exc:
        st.error(str(exc))
        return

    pending = draft.visibility == "org" and not actor.is_admin
    state.flash(
        "success",
        f"Saved “{plain(draft.title)}”." + (" It will be visible organisation-wide once approved." if pending else ""),
    )
    state.clear_edit()
    state.go_to(state.PAGE_LIBRARY)
    st.rerun()
