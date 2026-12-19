"""Shared domain types and Pydantic schemas for OpsMemory."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

IncidentStatus = Literal[
    "open",
    "investigating",
    "pending_verification",
    "resolved",
]

IncidentSeverity = Literal["critical", "high", "medium", "low"]
IncidentEnvironment = Literal["dev", "staging", "prod", "unknown"]
AttemptOutcome = Literal["succeeded", "failed", "inconclusive"]
VerificationStatus = Literal["verified", "inconclusive", "rejected"]
VerificationMethod = Literal[
    "health_check",
    "error_rate_drop",
    "synthetic_test",
    "log_absence_check",
    "manual_check",
]

STATUS_LABELS: dict[str, str] = {
    "open": "Open",
    "investigating": "Investigating",
    "pending_verification": "Pending Verification",
    "resolved": "Resolved",
}

VERIFICATION_METHOD_LABELS: dict[str, str] = {
    "health_check": "Health check endpoint",
    "error_rate_drop": "Error rate / log metric drop",
    "synthetic_test": "Synthetic / smoke test",
    "log_absence_check": "Error signature absent in post-fix logs",
    "manual_check": "Manual runbook verification",
}

VERIFICATION_STATUS_LABELS: dict[str, str] = {
    "verified": "Evidence-supported verification",
    "inconclusive": "Inconclusive (insufficient evidence)",
    "rejected": "Rejected (issue persists)",
}

# Allowed transitions enforced in orchestration layer (DB trigger also enforces
# that 'resolved' requires an evidence-supported FixProof verification record).
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "open": {"investigating"},
    "investigating": {"pending_verification"},
    "pending_verification": {"resolved", "investigating"},
    "resolved": set(),
}


class DiagnosisResult(BaseModel):
    """Structured JSON response expected from Groq diagnosis."""

    summary: str = Field(..., min_length=5)
    likely_root_causes: list[str] = Field(default_factory=list)
    diagnostic_checks: list[str] = Field(default_factory=list)
    recommended_steps: list[str] = Field(default_factory=list)
    cautions_from_memory: list[str] = Field(default_factory=list)
    confidence_note: str = Field(
        default="Hypothesis based on sanitized excerpt; verify before applying changes."
    )
    model_used: str = ""
    generated_at: str = ""


class RedactionResult(BaseModel):
    """Outcome of server-side in-memory log redaction."""

    sanitized_text: str
    counts: dict[str, int] = Field(default_factory=dict)
    total_redactions: int = 0
    truncated: bool = False
    original_lines: int = 0
    kept_lines: int = 0
    sha256_hash: str = ""


class FixProofCheck(BaseModel):
    """Single deterministic criterion evaluated during FixProof submission."""

    key: str
    label: str
    passed: bool
    detail: str


class FixProofEvaluation(BaseModel):
    """Outcome of FixProof evidence-supported verification checks.

    Never claims proof of permanent resolution without live monitoring.
    """

    status: VerificationStatus
    status_label: str
    checks: list[FixProofCheck]
    checks_passed: bool
    missing_items: list[str] = Field(default_factory=list)
    note: str
