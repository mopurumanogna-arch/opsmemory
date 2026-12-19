"""Incident detail view: Hindsight recall, Groq diagnosis, attempts, and FixProof."""

from __future__ import annotations

import html
from typing import Any

import streamlit as st

from components.incident_cards import format_relative_time
from components.sidebar import navigate_to
from core.config import AppConfig
from core.models import (
    VERIFICATION_METHOD_LABELS,
    VERIFICATION_STATUS_LABELS,
)
from core.theme import badge_html, severity_badge_html, status_badge_html
from services.auth_service import AuthUser, can_write
from services.db_service import DatabaseError
from services.incident_service import IncidentService
from services.redactor import format_redaction_summary, redact_text


def _render_diagnosis_block(diagnosis: dict[str, Any]) -> None:
    summary = html.escape(str(diagnosis.get("summary", "")))
    model = html.escape(str(diagnosis.get("model_used", "")))
    gen_at = format_relative_time(str(diagnosis.get("generated_at", "")))

    st.markdown(
        '<div class="om-card">'
        f'<div class="om-card-title">AI Diagnosis Summary</div>'
        f'<p style="margin: 0.45rem 0;">{summary}</p>'
        f'<div class="om-card-meta">Model: {model} &middot; Generated {html.escape(gen_at)}</div>'
        "</div>",
        unsafe_allow_html=True,
    )

    sections = [
        ("Likely Root Causes", diagnosis.get("likely_root_causes") or []),
        ("Diagnostic Checks", diagnosis.get("diagnostic_checks") or []),
        ("Recommended Steps", diagnosis.get("recommended_steps") or []),
        ("Cautions from Past Memory", diagnosis.get("cautions_from_memory") or []),
    ]
    for heading, items in sections:
        if items:
            st.markdown(f"**{heading}**")
            for item in items:
                st.markdown(f"- {item}")

    note = str(diagnosis.get("confidence_note") or "").strip()
    if note:
        st.caption(note)


def render_incident_detail(config: AppConfig, user: AuthUser) -> None:
    incident_id = st.session_state.get("selected_incident_id")
    if not incident_id:
        st.info("Select an incident from Home or History to view details.")
        if st.button("Back to Home"):
            navigate_to("home")
            st.rerun()
        return

    svc = IncidentService(config, user)
    try:
        incident = svc.db.get_incident(incident_id)
        if incident is None:
            st.info("Incident not found.")
            if st.button("Back to Home"):
                navigate_to("home")
                st.rerun()
            return
        attempts = svc.db.list_attempts(incident_id)
        fixproofs = svc.db.list_fixproofs(incident_id)
    except DatabaseError as exc:
        st.info(str(exc))
        return

    if st.button("← Back to Home", key="detail_back_home"):
        navigate_to("home")
        st.rerun()

    code = html.escape(str(incident.get("incident_code", "")))
    title = html.escape(str(incident.get("title", "")))
    service = html.escape(str(incident.get("service", "")))
    env = html.escape(str(incident.get("environment", "")))
    status = str(incident.get("status", "open"))
    severity = str(incident.get("severity", "medium"))
    created = format_relative_time(str(incident.get("created_at", "")))

    st.markdown(
        f'<h1 class="om-greeting">{code} &middot; {title}</h1>'
        '<div style="margin-bottom: 0.75rem;">'
        f"{status_badge_html(status)}"
        f"{severity_badge_html(severity)}"
        f'<span class="om-card-meta">&nbsp;{service} &middot; {env} &middot; Opened {html.escape(created)}</span>'
        "</div>",
        unsafe_allow_html=True,
    )

    st.markdown(f"**Symptoms**\n\n{incident.get('symptoms', '')}")

    excerpt = str(incident.get("sanitized_log_excerpt") or "").strip()
    if excerpt:
        redaction_meta = incident.get("redaction_summary") or {}
        counts = redaction_meta.get("counts") or {}
        with st.expander("Sanitized log excerpt (redacted before storage)", expanded=False):
            st.caption(format_redaction_summary(counts))
            st.code(excerpt, language="text")

    # ------------------------------------------------------------------
    # 1. Hindsight Recall & Groq Diagnosis (explicit click only)
    # ------------------------------------------------------------------
    st.markdown(
        '<div class="om-section-title">Diagnosis &amp; Hindsight Memory Recall</div>',
        unsafe_allow_html=True,
    )

    calls_used = int(st.session_state.get("diag_calls_used", 0))
    call_cap = config.max_diagnosis_calls_per_session

    if can_write(user) and status != "resolved":
        btn_label = (
            "Re-run Hindsight Recall & Groq Diagnosis"
            if incident.get("ai_diagnosis")
            else "Run Hindsight Recall & Groq Diagnosis"
        )
        col_btn, col_cap = st.columns([2.2, 1.5], vertical_alignment="center")
        with col_btn:
            run_diag = st.button(
                btn_label,
                type="primary",
                disabled=(calls_used >= call_cap),
                key=f"run_diag_{incident_id}",
                use_container_width=True,
            )
        with col_cap:
            st.caption(f"Session diagnosis calls: {calls_used}/{call_cap} (free-quota guard)")

        if calls_used >= call_cap:
            st.info(
                "Session diagnosis call ceiling reached to protect your free Groq quota. "
                "Existing saved diagnoses remain visible."
            )

        if run_diag:
            with st.spinner("Recalling similar incidents from Hindsight and running Groq diagnosis..."):
                res = svc.run_diagnosis(incident)
            st.session_state["diag_calls_used"] = calls_used + 1
            if res.recall_result is not None:
                st.session_state[f"last_recall_{incident_id}"] = [
                    {"type": m.memory_type, "text": m.text}
                    for m in res.recall_result.items
                ]
            for notice in res.notices:
                st.info(notice)
            if not res.ok:
                st.info(res.error or "Diagnosis could not be completed.")
            else:
                st.rerun()

    # Show latest recalled memories from this session if available
    recalled = st.session_state.get(f"last_recall_{incident_id}")
    if recalled is not None:
        with st.expander(f"Similar memories recalled from Hindsight ({len(recalled)})", expanded=True):
            if not recalled:
                st.caption("No closely matching prior incidents found in Hindsight memory yet.")
            else:
                for item in recalled:
                    mtype = html.escape(str(item.get("type", "memory")))
                    mtext = html.escape(str(item.get("text", "")))
                    st.markdown(
                        f'<div class="om-card">{badge_html(mtype, "mid")} {mtext}</div>',
                        unsafe_allow_html=True,
                    )

    if incident.get("ai_diagnosis"):
        _render_diagnosis_block(incident["ai_diagnosis"])
    else:
        st.markdown(
            '<div class="om-empty">No diagnosis generated yet. Click the button above to recall prior incidents from Hindsight and diagnose with Groq.</div>',
            unsafe_allow_html=True,
        )

    # ------------------------------------------------------------------
    # 2. Resolution Attempts (failed & succeeded retained in Hindsight)
    # ------------------------------------------------------------------
    st.markdown(
        '<div class="om-section-title">Resolution Attempts</div>',
        unsafe_allow_html=True,
    )

    if attempts:
        for att in attempts:
            outcome = str(att.get("outcome", "inconclusive"))
            variant = "strong" if outcome == "succeeded" else "muted"
            mem_badge = (
                badge_html("Retained in Hindsight", "mid")
                if att.get("memory_retained")
                else badge_html("Supabase only", "muted")
            )
            action_txt = html.escape(str(att.get("action_taken", "")))
            notes_txt = html.escape(str(att.get("notes") or ""))
            when = format_relative_time(str(att.get("created_at", "")))
            st.markdown(
                '<div class="om-card">'
                f'{badge_html(outcome.capitalize(), variant)}'
                f"{mem_badge}"
                f'<span class="om-card-meta">{html.escape(when)}</span>'
                f'<div style="margin-top:0.4rem;"><strong>{action_txt}</strong></div>'
                + (f'<div class="om-card-meta">{notes_txt}</div>' if notes_txt else "")
                + "</div>",
                unsafe_allow_html=True,
            )
    else:
        st.markdown(
            '<div class="om-empty">No resolution attempts recorded yet.</div>',
            unsafe_allow_html=True,
        )

    if can_write(user) and status != "resolved":
        with st.expander("Log a resolution attempt", expanded=(status in ("open", "investigating"))):
            with st.form(f"attempt_form_{incident_id}", clear_on_submit=True):
                action_taken = st.text_input(
                    "Action taken",
                    placeholder="e.g., Increased DB connection pool max size from 10 to 40",
                )
                outcome = st.selectbox(
                    "Outcome",
                    options=["failed", "succeeded", "inconclusive"],
                    format_func=lambda v: {
                        "failed": "Failed (retained in Hindsight to warn future engineers)",
                        "succeeded": "Succeeded (moves to Pending Verification for FixProof)",
                        "inconclusive": "Inconclusive",
                    }[v],
                )
                notes = st.text_area(
                    "Notes / observations",
                    placeholder="What happened after this attempt?",
                    height=80,
                )
                att_submit = st.form_submit_button("Save attempt", type="primary")

            if att_submit:
                if len(action_taken.strip()) < 5:
                    st.info("Please describe the action taken (at least 5 characters).")
                else:
                    try:
                        with st.spinner("Saving attempt and syncing outcome to Hindsight..."):
                            att_res = svc.record_resolution_attempt(
                                incident=incident,
                                action_taken=action_taken,
                                outcome=outcome,
                                notes=notes,
                            )
                        for notice in att_res.notices:
                            st.info(notice)
                        st.rerun()
                    except DatabaseError as exc:
                        st.info(str(exc))

    # ------------------------------------------------------------------
    # 3. FixProof Evidence-Supported Verification
    # ------------------------------------------------------------------
    st.markdown(
        '<div class="om-section-title">FixProof &middot; Evidence-Supported Verification</div>',
        unsafe_allow_html=True,
    )

    st.markdown(
        '<div class="om-notice">'
        "FixProof evaluates submitted post-fix evidence and human attestation against "
        "explicit criteria. An <strong>evidence-supported verification</strong> outcome "
        "confirms the submitted evidence meets those criteria — it does <em>not</em> "
        "guarantee permanent resolution without ongoing live monitoring. Insufficient "
        "evidence results in <strong>Inconclusive</strong>, not Resolved."
        "</div>",
        unsafe_allow_html=True,
    )

    if fixproofs:
        for fp in fixproofs:
            vstatus = str(fp.get("verification_status", "inconclusive"))
            vlabel = VERIFICATION_STATUS_LABELS.get(vstatus, vstatus)
            vvariant = "strong" if vstatus == "verified" else "muted"
            when = format_relative_time(str(fp.get("verified_at", "")))
            method_label = VERIFICATION_METHOD_LABELS.get(
                str(fp.get("verification_method", "")),
                str(fp.get("verification_method", "")),
            )
            st.markdown(
                '<div class="om-card">'
                f"{badge_html(vlabel, vvariant)}"
                f'<span class="om-card-meta">{html.escape(method_label)} &middot; {html.escape(when)}</span>'
                f'<div style="margin-top:0.45rem;"><strong>Expected:</strong> {html.escape(str(fp.get("expected_condition", "")))}</div>'
                f'<div><strong>Observed:</strong> {html.escape(str(fp.get("observed_result", "")))}</div>'
                "</div>",
                unsafe_allow_html=True,
            )
            with st.expander("View redacted verification evidence & criteria", expanded=False):
                ev_text = str(fp.get("evidence_excerpt") or "").strip()
                if ev_text:
                    st.code(ev_text, language="text")
                checks = (fp.get("check_results") or {}).get("checks") or []
                for c in checks:
                    mark = "PASS" if c.get("passed") else "MISSING"
                    st.markdown(f"- **{mark}** — {c.get('label')}: {c.get('detail')}")

    if can_write(user) and status != "resolved":
        succeeded_attempts = [a for a in attempts if a.get("outcome") == "succeeded"]
        if status != "pending_verification" and not succeeded_attempts:
            st.caption(
                "Record a resolution attempt marked 'succeeded' above to begin FixProof verification."
            )
        else:
            with st.expander(
                "Submit FixProof verification evidence",
                expanded=(status == "pending_verification"),
            ):
                attempt_map: dict[str, dict[str, Any]] = {
                    a["id"]: a for a in succeeded_attempts
                }
                with st.form(f"fixproof_form_{incident_id}", clear_on_submit=False):
                    selected_attempt_id = st.selectbox(
                        "Linked succeeded attempt",
                        options=list(attempt_map.keys()) if attempt_map else [""],
                        format_func=lambda aid: (
                            attempt_map[aid]["action_taken"][:80]
                            if aid in attempt_map
                            else "No succeeded attempt linked"
                        ),
                    )
                    method = st.selectbox(
                        "Verification method",
                        options=list(VERIFICATION_METHOD_LABELS.keys()),
                        format_func=lambda m: VERIFICATION_METHOD_LABELS[m],
                    )
                    expected_condition = st.text_input(
                        "Expected post-fix condition",
                        placeholder="e.g., GET /health returns HTTP 200 and p95 latency stays below 300ms",
                    )
                    observed_result = st.text_input(
                        "Observed post-fix result",
                        placeholder="e.g., 20 consecutive /health probes returned HTTP 200 with p95 145ms",
                    )
                    raw_evidence = st.text_area(
                        "Verification evidence excerpt (redacted server-side in memory before storage)",
                        placeholder="Paste sanitized health-check output, test summary, or metric reading (min 30 non-whitespace chars)...",
                        height=120,
                    )
                    issue_persists = st.checkbox(
                        "Post-fix evidence shows the issue still persists (marks Rejected and returns to Investigating)",
                        value=False,
                    )
                    human_attested = st.checkbox(
                        "Human attestation: I captured this evidence after applying the fix and confirm it reflects the observed state.",
                        value=False,
                    )
                    fp_submit = st.form_submit_button(
                        "Evaluate & submit FixProof",
                        type="primary",
                        use_container_width=True,
                    )

                if fp_submit:
                    redacted_ev = redact_text(raw_evidence)
                    linked_attempt = attempt_map.get(selected_attempt_id)
                    try:
                        with st.spinner("Redacting evidence and evaluating FixProof criteria..."):
                            fp_res = svc.submit_fixproof(
                                incident=incident,
                                attempt=linked_attempt,
                                verification_method=method,
                                expected_condition=expected_condition,
                                observed_result=observed_result,
                                redacted_evidence=redacted_ev,
                                human_attested=human_attested,
                                issue_persists=issue_persists,
                            )
                        ev_summary = format_redaction_summary(redacted_ev.counts)
                        if fp_res.evaluation:
                            st.info(
                                f"{fp_res.evaluation.status_label}: {fp_res.evaluation.note} "
                                f"({ev_summary})"
                            )
                            if fp_res.evaluation.missing_items:
                                st.markdown("**Missing criteria:**")
                                for item in fp_res.evaluation.missing_items:
                                    st.markdown(f"- {item}")
                        for notice in fp_res.notices:
                            st.info(notice)
                        if fp_res.evaluation and fp_res.evaluation.status in ("verified", "rejected"):
                            st.rerun()
                    except DatabaseError as exc:
                        st.info(str(exc))
    elif status == "resolved":
        sync_label = (
            "Retained in Hindsight memory."
            if incident.get("memory_synced")
            else "Saved in Supabase (Hindsight sync pending or unavailable)."
        )
        st.caption(
            f"Incident marked Resolved via evidence-supported verification. {sync_label} "
            "Continue live monitoring as appropriate."
        )
