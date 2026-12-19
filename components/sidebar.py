"""Compact navigation sidebar with search bar and per-session theme toggle."""

from __future__ import annotations

import html

import streamlit as st

from core.config import AppConfig
from core.theme import get_theme_mode, toggle_theme_mode
from services.auth_service import AuthUser, sign_out

NAV_ITEMS: list[tuple[str, str]] = [
    ("home", "Home"),
    ("new_incident", "New Incident"),
    ("history", "History"),
    ("patterns", "Patterns"),
    ("audit", "Audit"),
]


def navigate_to(page: str, *, incident_id: str | None = None) -> None:
    st.session_state["current_page"] = page
    if incident_id is not None:
        st.session_state["selected_incident_id"] = incident_id


def render_sidebar(config: AppConfig, user: AuthUser) -> str:
    """Render the compact sidebar and return the active page key."""
    active = st.session_state.get("current_page", "home")

    with st.sidebar:
        st.markdown(
            '<div class="om-brand">OpsMemory</div>'
            '<div class="om-brand-sub">Engineering Incident Intelligence</div>',
            unsafe_allow_html=True,
        )

        # Compact search bar (routes cleanly to History on query)
        with st.form("sidebar_search_form", border=False, clear_on_submit=False):
            query = st.text_input(
                "Search incidents",
                value=st.session_state.get("global_search", ""),
                placeholder="Search incidents...",
                label_visibility="collapsed",
            )
            submitted = st.form_submit_button("Search", use_container_width=True)
        if submitted:
            st.session_state["global_search"] = query.strip()
            if query.strip():
                navigate_to("history")
                st.rerun()

        st.divider()

        # Compact navigation
        for page_key, label in NAV_ITEMS:
            is_active = active == page_key or (
                active == "incident_detail" and page_key == "history"
            )
            if st.button(
                label,
                key=f"nav_{page_key}",
                type="primary" if is_active else "secondary",
                use_container_width=True,
            ):
                if page_key == "history" and not st.session_state.get("global_search"):
                    st.session_state["global_search"] = ""
                navigate_to(page_key)
                st.rerun()

        st.divider()

        # Per-session dark/light theme toggle (never mutates global st._config)
        current_mode = get_theme_mode()
        toggle_label = "Switch to Dark mode" if current_mode == "light" else "Switch to Light mode"
        if st.button(toggle_label, key="theme_toggle_btn", use_container_width=True):
            toggle_theme_mode()
            st.rerun()

        st.divider()

        safe_name = html.escape(user.display_name)
        safe_role = html.escape(user.role.capitalize())
        st.markdown(
            f'<div class="om-card-meta"><strong>{safe_name}</strong><br/>'
            f'{safe_role} &middot; Demo workspace</div>',
            unsafe_allow_html=True,
        )
        if st.button("Sign out", key="signout_btn", use_container_width=True):
            sign_out(config)
            st.rerun()

    return st.session_state.get("current_page", "home")
