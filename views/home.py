"""Minimal, calm homepage for OpsMemory.

Strictly contains ONLY:
  - Simple greeting
  - One prominent New Incident button
  - Needs Your Attention section
  - Recently Resolved section
No charts, KPI statistics, or extra clutter on the homepage.
"""

from __future__ import annotations

import html
from datetime import datetime

import streamlit as st

from components.incident_cards import render_incident_row
from components.sidebar import navigate_to
from core.config import AppConfig
from services.auth_service import AuthUser, can_write
from services.db_service import DatabaseError, DBService


def _greeting_prefix() -> str:
    hour = datetime.now().hour
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"


def render_home(config: AppConfig, user: AuthUser) -> None:
    safe_name = html.escape(user.display_name)
    st.markdown(
        f'<h1 class="om-greeting">{_greeting_prefix()}, {safe_name}</h1>'
        '<p class="om-subtitle">Review active incidents or capture a new one.</p>',
        unsafe_allow_html=True,
    )

    if can_write(user):
        if st.button("+ New Incident", type="primary", key="home_new_incident_cta"):
            navigate_to("new_incident")
            st.rerun()
    else:
        st.markdown(
            '<div class="om-notice">Read-only viewer role. Contact an administrator to log incidents.</div>',
            unsafe_allow_html=True,
        )

    db = DBService(config, user)
    try:
        attention = db.list_incidents(
            statuses=["open", "investigating", "pending_verification"],
            limit=5,
        )
        resolved = db.list_incidents(statuses=["resolved"], limit=5)
    except DatabaseError as exc:
        st.info(str(exc))
        return

    st.markdown('<div class="om-section-title">Needs Your Attention</div>', unsafe_allow_html=True)
    if not attention:
        st.markdown(
            '<div class="om-empty">Nothing needs your attention right now.</div>',
            unsafe_allow_html=True,
        )
    else:
        for inc in attention:
            if render_incident_row(inc, key_prefix="home_attn"):
                navigate_to("incident_detail", incident_id=inc["id"])
                st.rerun()

    st.markdown('<div class="om-section-title">Recently Resolved</div>', unsafe_allow_html=True)
    if not resolved:
        st.markdown(
            '<div class="om-empty">No incidents have completed evidence-supported verification yet.</div>',
            unsafe_allow_html=True,
        )
    else:
        for inc in resolved:
            if render_incident_row(inc, key_prefix="home_res"):
                navigate_to("incident_detail", incident_id=inc["id"])
                st.rerun()
