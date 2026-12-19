"""Searchable incident history view."""

from __future__ import annotations

import streamlit as st

from components.incident_cards import render_incident_row
from components.sidebar import navigate_to
from core.config import AppConfig
from core.models import STATUS_LABELS
from services.auth_service import AuthUser
from services.db_service import DatabaseError, DBService


def render_history(config: AppConfig, user: AuthUser) -> None:
    st.markdown(
        '<h1 class="om-greeting">Incident History</h1>'
        '<p class="om-subtitle">Search and filter structured incident records from Supabase.</p>',
        unsafe_allow_html=True,
    )

    col_q, col_s = st.columns([2.4, 1.2])
    with col_q:
        search = st.text_input(
            "Filter by code, title, service, or symptom",
            value=st.session_state.get("global_search", ""),
            placeholder="Filter incidents...",
        )
        st.session_state["global_search"] = search
    with col_s:
        status_choice = st.selectbox(
            "Status",
            options=["all", "open", "investigating", "pending_verification", "resolved"],
            format_func=lambda v: "All statuses" if v == "all" else STATUS_LABELS[v],
        )

    db = DBService(config, user)
    try:
        incidents = db.list_incidents(
            statuses=None if status_choice == "all" else [status_choice],
            search=search,
            limit=100,
        )
    except DatabaseError as exc:
        st.info(str(exc))
        return

    if not incidents:
        st.markdown(
            '<div class="om-empty">No incidents match your current filter.</div>',
            unsafe_allow_html=True,
        )
        return

    st.caption(f"Showing {len(incidents)} incident(s).")
    for inc in incidents:
        if render_incident_row(inc, key_prefix="hist"):
            navigate_to("incident_detail", incident_id=inc["id"])
            st.rerun()
