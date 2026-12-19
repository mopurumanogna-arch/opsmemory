"""Minimal sign-in view (pre-created demo engineer account; no public signup)."""

from __future__ import annotations

import streamlit as st

from core.config import AppConfig
from core.theme import get_theme_mode, toggle_theme_mode
from services.auth_service import sign_in


def render_login(config: AppConfig) -> None:
    col_left, col_mid, col_right = st.columns([1, 1.8, 1])
    with col_mid:
        st.markdown(
            '<div style="height: 2.5rem;"></div>'
            '<div class="om-greeting">OpsMemory</div>'
            '<div class="om-subtitle">'
            "Calm engineering incident intelligence &amp; persistent operational memory."
            "</div>",
            unsafe_allow_html=True,
        )

        with st.form("login_form", clear_on_submit=False):
            email = st.text_input("Email", placeholder="engineer@example.com")
            password = st.text_input("Password", type="password", placeholder="Password")
            submitted = st.form_submit_button(
                "Sign in", type="primary", use_container_width=True
            )

        if submitted:
            with st.spinner("Signing in..."):
                user, err = sign_in(config, email, password)
            if user is not None:
                st.session_state["current_page"] = "home"
                st.rerun()
            else:
                st.info(err or "Sign-in failed.")

        st.markdown(
            '<div class="om-notice">'
            "Public self-registration is disabled for this demo workspace. "
            "Use your pre-created Supabase Auth engineer account."
            "</div>",
            unsafe_allow_html=True,
        )

        current_mode = get_theme_mode()
        toggle_label = "Dark mode" if current_mode == "light" else "Light mode"
        if st.button(toggle_label, key="login_theme_toggle"):
            toggle_theme_mode()
            st.rerun()
