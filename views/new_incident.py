"""Incident submission, log upload, server-side redaction preview & confirm gate."""

from __future__ import annotations

import html

import streamlit as st

from components.sidebar import navigate_to
from core.config import AppConfig
from services.auth_service import AuthUser, can_write
from services.db_service import DatabaseError
from services.incident_service import IncidentService
from services.redactor import format_redaction_summary, redact_text
from services.validators import (
    ValidationError,
    validate_and_decode_upload,
    validate_incident_fields,
)

DRAFT_KEY = "new_incident_draft"


def render_new_incident(config: AppConfig, user: AuthUser) -> None:
    st.markdown(
        '<h1 class="om-greeting">New Incident</h1>'
        '<p class="om-subtitle">Validate and redact log excerpts before storing or analyzing.</p>',
        unsafe_allow_html=True,
    )

    if not can_write(user):
        st.info("Your account has read-only access and cannot create incidents.")
        return

    st.markdown(
        '<div class="om-notice">'
        "<strong>Upload &amp; redaction notice:</strong> Files and pasted logs reach the "
        "Streamlit application server over HTTPS first, where validation and server-side "
        "redaction run in memory <em>before</em> anything is saved to Supabase or sent to "
        "Groq or Hindsight. Raw logs are never written to disk. Do not upload raw production "
        "logs containing live credentials or regulated personal data."
        "</div>",
        unsafe_allow_html=True,
    )

    draft = st.session_state.get(DRAFT_KEY)

    # Step 1: Collect incident metadata + optional log upload/paste
    with st.form("incident_intake_form", clear_on_submit=False):
        title = st.text_input(
            "Title",
            value=draft["title"] if draft else "",
            placeholder="e.g., Auth API returning 504 timeouts after deploy",
        )
        col1, col2, col3 = st.columns(3)
        with col1:
            service = st.text_input(
                "Service",
                value=draft["service"] if draft else "",
                placeholder="e.g., auth-api",
            )
        with col2:
            env_options = ["staging", "dev", "prod", "unknown"]
            env_idx = env_options.index(draft["environment"]) if draft else 0
            environment = st.selectbox("Environment", env_options, index=env_idx)
        with col3:
            sev_options = ["high", "critical", "medium", "low"]
            sev_idx = sev_options.index(draft["severity"]) if draft else 0
            severity = st.selectbox("Severity", sev_options, index=sev_idx)

        symptoms = st.text_area(
            "Symptoms",
            value=draft["symptoms"] if draft else "",
            placeholder="Describe observed behavior, affected endpoints, and timing.",
            height=100,
        )

        uploaded = st.file_uploader(
            "Upload log file (optional — .log, .txt, .json, .csv, max 1 MB)",
            type=["log", "txt", "json", "csv"],
        )
        pasted_log = st.text_area(
            "Or paste a log excerpt (optional)",
            placeholder="Paste relevant error lines here...",
            height=130,
        )

        preview_btn = st.form_submit_button(
            "Validate & preview redacted excerpt",
            type="primary",
            use_container_width=True,
        )

    if preview_btn:
        try:
            clean_title, clean_service, clean_symptoms = validate_incident_fields(
                title=title, service=service, symptoms=symptoms
            )
            raw_excerpt = ""
            safe_filename: str | None = None
            evidence_type = "diagnostic_note"

            if uploaded is not None:
                safe_filename, raw_excerpt = validate_and_decode_upload(
                    uploaded.name, uploaded.getvalue()
                )
                evidence_type = "log_upload"
                if pasted_log.strip():
                    raw_excerpt = raw_excerpt + "\n" + pasted_log.strip()
            elif pasted_log.strip():
                raw_excerpt = pasted_log.strip()
                evidence_type = "stack_trace"

            redaction = redact_text(raw_excerpt)
            st.session_state[DRAFT_KEY] = {
                "title": clean_title,
                "service": clean_service,
                "environment": environment,
                "severity": severity,
                "symptoms": clean_symptoms,
                "filename": safe_filename,
                "evidence_type": evidence_type,
                "redaction": redaction.model_dump(),
            }
            draft = st.session_state[DRAFT_KEY]
        except ValidationError as exc:
            st.info(str(exc))
            return

    # Step 2: Mandatory sanitized preview & explicit confirmation gate
    if draft:
        redaction_data = draft["redaction"]
        st.markdown('<div class="om-section-title">Sanitized Preview &amp; Confirmation</div>', unsafe_allow_html=True)

        summary_text = format_redaction_summary(redaction_data["counts"])
        trunc_note = ""
        if redaction_data["truncated"]:
            trunc_note = (
                f" Truncated from {redaction_data['original_lines']} lines to "
                f"{redaction_data['kept_lines']} lines for safety and free-tier limits."
            )
        st.markdown(
            f'<div class="om-notice">{html.escape(summary_text + trunc_note)}</div>',
            unsafe_allow_html=True,
        )

        edited_excerpt = st.text_area(
            "Sanitized excerpt to save (you may remove additional lines before saving)",
            value=redaction_data["sanitized_text"],
            height=200,
            key="sanitized_excerpt_editor",
        )

        confirm = st.checkbox(
            "I reviewed this sanitized excerpt and confirm it contains no unredacted "
            "credentials, secrets, or sensitive personal data.",
            key="confirm_redacted_checkbox",
        )

        col_save, col_cancel = st.columns([2, 1])
        with col_save:
            save_clicked = st.button(
                "Create Incident",
                type="primary",
                disabled=not confirm,
                use_container_width=True,
            )
        with col_cancel:
            if st.button("Discard draft", use_container_width=True):
                st.session_state.pop(DRAFT_KEY, None)
                st.rerun()

        if save_clicked:
            # Re-run redactor on any manual edits so nothing unredacted slips through.
            final_redaction = redact_text(edited_excerpt)
            merged_counts = dict(redaction_data["counts"])
            for k, v in final_redaction.counts.items():
                merged_counts[k] = merged_counts.get(k, 0) + v
            final_redaction.counts = merged_counts
            final_redaction.total_redactions = sum(merged_counts.values())

            service_layer = IncidentService(config, user)
            try:
                with st.spinner("Saving sanitized incident to Supabase..."):
                    incident = service_layer.create_sanitized_incident(
                        title=draft["title"],
                        service=draft["service"],
                        environment=draft["environment"],
                        severity=draft["severity"],
                        symptoms=draft["symptoms"],
                        redaction=final_redaction,
                        evidence_filename=draft["filename"],
                        evidence_type=draft["evidence_type"],
                    )
                st.session_state.pop(DRAFT_KEY, None)
                navigate_to("incident_detail", incident_id=incident["id"])
                st.rerun()
            except DatabaseError as exc:
                st.info(str(exc))
