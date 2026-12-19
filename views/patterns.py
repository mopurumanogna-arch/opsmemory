"""Basic recurring pattern analysis + ON-DEMAND Hindsight reflect."""

from __future__ import annotations

import html
from collections import Counter

import streamlit as st

from core.config import AppConfig
from core.models import STATUS_LABELS
from services.auth_service import AuthUser
from services.db_service import DatabaseError, DBService
from services.memory_service import MemoryService


def render_patterns(config: AppConfig, user: AuthUser) -> None:
    st.markdown(
        '<h1 class="om-greeting">Recurring Patterns</h1>'
        '<p class="om-subtitle">'
        "Exact incident counts from Supabase paired with on-demand Hindsight reflection."
        "</p>",
        unsafe_allow_html=True,
    )

    db = DBService(config, user)
    try:
        incidents = db.list_incidents(limit=200)
    except DatabaseError as exc:
        st.info(str(exc))
        return

    st.markdown('<div class="om-section-title">Structured Counts (Supabase)</div>', unsafe_allow_html=True)
    if not incidents:
        st.markdown(
            '<div class="om-empty">No incidents recorded yet.</div>',
            unsafe_allow_html=True,
        )
    else:
        service_counts = Counter(str(i.get("service", "unknown")) for i in incidents)
        status_counts = Counter(str(i.get("status", "open")) for i in incidents)
        severity_counts = Counter(str(i.get("severity", "medium")) for i in incidents)

        col1, col2, col3 = st.columns(3)
        with col1:
            st.markdown("**By Service**")
            for svc_name, cnt in service_counts.most_common(8):
                st.markdown(f"- {svc_name}: **{cnt}**")
        with col2:
            st.markdown("**By Status**")
            for st_key, cnt in status_counts.most_common():
                st.markdown(f"- {STATUS_LABELS.get(st_key, st_key)}: **{cnt}**")
        with col3:
            st.markdown("**By Severity**")
            for sev_key, cnt in severity_counts.most_common():
                st.markdown(f"- {sev_key.capitalize()}: **{cnt}**")

    # On-demand Hindsight reflect ONLY here (never runs on every diagnosis)
    st.markdown(
        '<div class="om-section-title">Memory Synthesis (On-Demand Hindsight Reflect)</div>',
        unsafe_allow_html=True,
    )
    st.caption(
        "Reflect runs only when clicked (budget='low') and is cached for this session "
        "to protect your free Hindsight credits."
    )

    used = int(st.session_state.get("reflect_calls_used", 0))
    cap = config.max_reflect_calls_per_session

    col_btn, col_info = st.columns([2, 1.5], vertical_alignment="center")
    with col_btn:
        run_reflect = st.button(
            "Run Pattern Reflection",
            type="primary",
            disabled=(used >= cap),
            key="run_patterns_reflect_btn",
            use_container_width=True,
        )
    with col_info:
        st.caption(f"Session reflect calls: {used}/{cap}")

    if run_reflect:
        memory = MemoryService(config)
        with st.spinner("Reflecting over retained incident memories in Hindsight..."):
            res = memory.reflect_patterns(
                query=(
                    "Identify recurring operational incident patterns across services, "
                    "highlight remediation attempts that failed, and summarize "
                    "evidence-supported resolutions worth reusing."
                )
            )
        st.session_state["reflect_calls_used"] = used + 1
        if res.ok:
            st.session_state["last_pattern_reflection"] = {
                "text": res.text,
                "based_on_count": res.based_on_count,
            }
            db.log_audit(
                event_type="memory.reflected",
                entity_type="memory",
                metadata={"based_on_count": res.based_on_count},
            )
        else:
            st.info(res.error or "Pattern reflection could not be completed.")

    cached = st.session_state.get("last_pattern_reflection")
    if cached:
        safe_text = html.escape(str(cached.get("text", "")))
        based_count = int(cached.get("based_on_count", 0))
        meta = (
            f"Grounded in {based_count} referenced memory item(s)."
            if based_count > 0
            else "Synthesized from accumulated Hindsight memory."
        )
        st.markdown(
            '<div class="om-card">'
            f'<div style="white-space: pre-wrap;">{safe_text}</div>'
            f'<div class="om-card-meta" style="margin-top:0.6rem;">{html.escape(meta)}</div>'
            "</div>",
            unsafe_allow_html=True,
        )
