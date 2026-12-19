"""Chronological append-only audit activity view."""

from __future__ import annotations

import html

import streamlit as st

from components.incident_cards import format_relative_time
from core.config import AppConfig
from core.theme import badge_html
from services.auth_service import AuthUser
from services.db_service import DatabaseError, DBService


def render_audit(config: AppConfig, user: AuthUser) -> None:
    st.markdown(
        '<h1 class="om-greeting">Audit Activity</h1>'
        '<p class="om-subtitle">Chronological append-only trail of incident, memory, and FixProof events.</p>',
        unsafe_allow_html=True,
    )

    db = DBService(config, user)
    try:
        events = db.list_audit_events(limit=80)
    except DatabaseError as exc:
        st.info(str(exc))
        return

    if not events:
        st.markdown(
            '<div class="om-empty">No audit events recorded yet.</div>',
            unsafe_allow_html=True,
        )
        return

    for ev in events:
        event_type = html.escape(str(ev.get("event_type", "")))
        actor = html.escape(str(ev.get("actor_email") or "system"))
        entity = html.escape(str(ev.get("entity_type", "")))
        when = format_relative_time(str(ev.get("created_at", "")))
        meta = ev.get("metadata") or {}
        meta_parts = [f"{k}={v}" for k, v in meta.items()]
        meta_str = html.escape(" · ".join(meta_parts))

        st.markdown(
            '<div class="om-card">'
            f'{badge_html(event_type, "mid")}'
            f'{badge_html(entity, "muted")}'
            f'<span class="om-card-meta">{actor} &middot; {html.escape(when)}</span>'
            + (f'<div class="om-card-meta">{meta_str}</div>' if meta_str else "")
            + "</div>",
            unsafe_allow_html=True,
        )
