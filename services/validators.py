"""Input validation and deterministic FixProof evidence evaluation."""

from __future__ import annotations

import os
import re

from core.models import (
    VERIFICATION_METHOD_LABELS,
    VERIFICATION_STATUS_LABELS,
    FixProofCheck,
    FixProofEvaluation,
)

ALLOWED_EXTENSIONS = {".log", ".txt", ".json", ".csv"}
MAX_UPLOAD_BYTES = 1 * 1024 * 1024  # 1 MB strict cap
MIN_EVIDENCE_CHARS = 30

_PLACEHOLDER_EVIDENCE = {
    "fixed",
    "done",
    "ok",
    "okay",
    "working",
    "works",
    "works now",
    "resolved",
    "looks good",
    "lgtm",
    "n/a",
    "na",
    "none",
    "test",
    "tested",
}


class ValidationError(ValueError):
    """Raised when user input or uploaded log fails safety checks."""


def sanitize_filename(filename: str | None) -> str | None:
    """Keep only a safe basename with no path traversal characters."""
    if not filename:
        return None
    base = os.path.basename(filename).strip()
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:120] or None


def validate_and_decode_upload(
    filename: str, raw_bytes: bytes
) -> tuple[str, str]:
    """Validate extension, size, and binary safety; decode to UTF-8 text."""
    safe_name = sanitize_filename(filename) or "upload.log"
    _, ext = os.path.splitext(safe_name.lower())
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValidationError(
            f"Unsupported file type '{ext or '(none)'}'. Allowed: {allowed}."
        )
    if len(raw_bytes) == 0:
        raise ValidationError("Uploaded file is empty.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise ValidationError(
            f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB safety limit."
        )
    if b"\x00" in raw_bytes[:4096]:
        raise ValidationError("File appears to be binary and was rejected.")

    text = raw_bytes.decode("utf-8", errors="replace")
    return safe_name, text


def validate_incident_fields(
    *,
    title: str,
    service: str,
    symptoms: str,
) -> tuple[str, str, str]:
    """Validate core incident fields and return trimmed strings."""
    t = title.strip()
    s = service.strip()
    sy = symptoms.strip()
    if len(t) < 3:
        raise ValidationError("Incident title must be at least 3 characters.")
    if len(s) < 2:
        raise ValidationError("Service name must be at least 2 characters.")
    if len(sy) < 5:
        raise ValidationError("Please provide at least a short symptom description.")
    return t[:180], s[:80], sy[:4000]


def normalize_service_tag(service: str) -> str:
    """Convert service name to a consistent lowercase tag slug."""
    slug = re.sub(r"[^a-z0-9]+", "-", service.lower().strip()).strip("-")
    return slug[:48] or "unknown"


def evaluate_fixproof(
    *,
    linked_attempt_outcome: str | None,
    verification_method: str,
    expected_condition: str,
    observed_result: str,
    sanitized_evidence: str,
    human_attested: bool,
    issue_persists: bool = False,
) -> FixProofEvaluation:
    """Evaluate submitted post-fix evidence deterministically.

    NOTE: Does NOT claim to prove a permanent production fix. When all
    criteria pass, the outcome is labeled 'Evidence-supported verification'
    and explicitly notes that live monitoring is still required.
    Insufficient evidence yields 'inconclusive', never 'verified'.
    """
    exp = expected_condition.strip()
    obs = observed_result.strip()
    ev = sanitized_evidence.strip()
    ev_compact = re.sub(r"\s+", "", ev)
    ev_lower = ev.lower().rstrip(".!")

    checks: list[FixProofCheck] = [
        FixProofCheck(
            key="linked_attempt",
            label="Linked resolution attempt marked succeeded",
            passed=(linked_attempt_outcome == "succeeded"),
            detail=(
                "Linked to a succeeded resolution attempt."
                if linked_attempt_outcome == "succeeded"
                else "Select a resolution attempt recorded with outcome 'succeeded'."
            ),
        ),
        FixProofCheck(
            key="verification_method",
            label="Verification method specified",
            passed=(verification_method in VERIFICATION_METHOD_LABELS),
            detail=(
                f"Method: {VERIFICATION_METHOD_LABELS[verification_method]}."
                if verification_method in VERIFICATION_METHOD_LABELS
                else "Choose how the post-fix check was performed."
            ),
        ),
        FixProofCheck(
            key="expected_condition",
            label="Explicit expected post-fix condition",
            passed=(len(exp) >= 10),
            detail=(
                "Expected post-fix condition documented."
                if len(exp) >= 10
                else "Describe the expected healthy condition (at least 10 characters)."
            ),
        ),
        FixProofCheck(
            key="observed_result",
            label="Observed post-fix result recorded",
            passed=(len(obs) >= 10 and obs.lower() != exp.lower()),
            detail=(
                "Observed post-fix result documented."
                if (len(obs) >= 10 and obs.lower() != exp.lower())
                else (
                    "Describe what you actually observed (at least 10 characters, "
                    "distinct from simply copying the expected condition)."
                )
            ),
        ),
        FixProofCheck(
            key="verification_evidence",
            label="Concrete post-fix verification evidence attached",
            passed=(
                len(ev_compact) >= MIN_EVIDENCE_CHARS
                and ev_lower not in _PLACEHOLDER_EVIDENCE
            ),
            detail=(
                f"Sanitized post-fix evidence excerpt attached ({len(ev_compact)} chars)."
                if (
                    len(ev_compact) >= MIN_EVIDENCE_CHARS
                    and ev_lower not in _PLACEHOLDER_EVIDENCE
                )
                else (
                    f"Attach at least {MIN_EVIDENCE_CHARS} non-whitespace characters of "
                    "concrete post-fix output (not a placeholder like 'fixed' or 'ok')."
                )
            ),
        ),
        FixProofCheck(
            key="human_attestation",
            label="Human attestation confirmed",
            passed=bool(human_attested),
            detail=(
                "Engineer attested that evidence reflects post-fix state."
                if human_attested
                else "Confirm the human attestation checkbox after capturing post-fix evidence."
            ),
        ),
    ]

    missing_items = [c.label for c in checks if not c.passed]

    if issue_persists:
        return FixProofEvaluation(
            status="rejected",
            status_label=VERIFICATION_STATUS_LABELS["rejected"],
            checks=checks,
            checks_passed=False,
            missing_items=missing_items,
            note=(
                "The verifier indicated the issue persists in post-fix checks. "
                "The incident returns to Investigating and the failure is retained in Hindsight."
            ),
        )

    if missing_items:
        return FixProofEvaluation(
            status="inconclusive",
            status_label=VERIFICATION_STATUS_LABELS["inconclusive"],
            checks=checks,
            checks_passed=False,
            missing_items=missing_items,
            note=(
                "Insufficient evidence for verification. The incident remains in "
                "Pending Verification until all required criteria are met."
            ),
        )

    return FixProofEvaluation(
        status="verified",
        status_label=VERIFICATION_STATUS_LABELS["verified"],
        checks=checks,
        checks_passed=True,
        missing_items=[],
        note=(
            "Evidence-supported verification recorded based on submitted post-fix evidence "
            "and human attestation. This does not guarantee permanent resolution without "
            "ongoing live monitoring."
        ),
    )
