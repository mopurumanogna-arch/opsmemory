"""Calm, strictly blue-only incident list rows and timestamp helpers."""

from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any

import streamlit as st

from core.theme import severity_badge_html, status_badge_html


def format_relative_time(iso_str: str | None) -> str:
    if not iso_str:
        return "just now"
    try:
        normalized = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        secs = int(max(delta.total_seconds(), 0))
        if secs < 60:
            return "just now"
        if secs < 3600:
            mins = secs // 60
            return f"{mins}m ago"
        if secs < 86400:
            hrs = secs // 3600
            return f"{hrs}h ago"
        days = secs // 86400
        return f"{days}d ago"
    except Exception:
        return iso_str[:10]


def render_incident_row(
    incident: dict[str, Any],
    *,
    key_prefix: str,
    on_open_label: str = "Open",
) -> bool:
    """Render a single calm incident card. Returns True if user clicked Open."""
    code = html.escape(str(incident.get("incident_code", "")))
    title = html.escape(str(incident.get("title", "Untitled incident")))
    service = html.escape(str(incident.get("service", "unknown")))
    env = html.escape(str(incident.get("environment", "unknown")))
    status = str(incident.get("status", "open"))
    severity = str(incident.get("severity", "medium"))
    updated = format_relative_time(
        str(incident.get("resolved_at") or incident.get("updated_at") or "")
    )

    col_info, col_action = st.columns([6, 1.3], vertical_alignment="center")
    with col_info:
        card = (
            '<div class="om-card">'
            f'<div class="om-card-title">{code} &middot; {title}</div>'
            '<div class="om-card-meta">'
            f'{status_badge_html(status)}'
            f'{severity_badge_html(severity)}'
            f'&nbsp;{service} &middot; {env} &middot; {html.escape(updated)}'
            "</div>"
            "</div>"
        )
        st.markdown(card, unsafe_allow_html=True)
    with col_action:
        return st.button(
            on_open_label,
            key=f"{key_prefix}_{incident['id']}",
            use_container_width=True,
        )
