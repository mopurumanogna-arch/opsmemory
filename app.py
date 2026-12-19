"""OpsMemory — Intelligent Engineering Knowledge & Incident Intelligence Platform."""

from __future__ import annotations

import streamlit as st

from components.sidebar import render_sidebar
from core.config import ConfigError, get_missing_keys, load_config
from core.theme import inject_theme_css
from services.auth_service import get_current_user
from views.audit import render_audit
from views.history import render_history
from views.home import render_home
from views.incident_detail import render_incident_detail
from views.login import render_login
from views.new_incident import render_new_incident
from views.patterns import render_patterns

st.set_page_config(
    page_title="OpsMemory",
    layout="wide",
    initial_sidebar_state="expanded",
)


def _render_setup_screen(missing: list[str], detail: str) -> None:
    st.markdown(
        '<h1 class="om-greeting">OpsMemory Setup Required</h1>'
        '<p class="om-subtitle">'
        "Configure your local secrets before launching the workspace."
        "</p>",
        unsafe_allow_html=True,
    )
    st.markdown(
        '<div class="om-notice">'
        "Copy <code>.streamlit/secrets.toml.example</code> to "
        "<code>.streamlit/secrets.toml</code> (gitignored) and populate these keys locally "
        "— or set them in Streamlit Community Cloud App Settings &rarr; Secrets."
        "</div>",
        unsafe_allow_html=True,
    )
    if missing:
        st.markdown("**Missing or placeholder keys:**")
        for key in missing:
            st.markdown(f"- `{key}`")
    else:
        st.info(detail)


def main() -> None:
    inject_theme_css()

    try:
        config = load_config()
    except ConfigError as exc:
        _render_setup_screen(get_missing_keys(), str(exc))
        return

    user = get_current_user(config)
    if user is None:
        render_login(config)
        return

    page = render_sidebar(config, user)

    routes = {
        "home": render_home,
        "new_incident": render_new_incident,
        "incident_detail": render_incident_detail,
        "history": render_history,
        "patterns": render_patterns,
        "audit": render_audit,
    }
    handler = routes.get(page, render_home)
    handler(config, user)


if __name__ == "__main__":
    main()
