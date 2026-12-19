"""Domain orchestration connecting redaction, DB, Hindsight, Groq, and FixProof."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.config import AppConfig
from core.models import ALLOWED_TRANSITIONS, DiagnosisResult, FixProofEvaluation, RedactionResult
from services.ai_service import AIService
from services.auth_service import AuthUser
from services.db_service import DBService
from services.memory_service import MemoryItem, MemoryRecallResult, MemoryService
from services.validators import evaluate_fixproof, normalize_service_tag


@dataclass
class DiagnosisWorkflowResult:
    ok: bool
    incident: dict[str, Any] | None = None
    diagnosis: DiagnosisResult | None = None
    recall_result: MemoryRecallResult | None = None
    quota_exhausted: bool = False
    error: str | None = None
    notices: list[str] = field(default_factory=list)


@dataclass
class AttemptWorkflowResult:
    ok: bool
    attempt: dict[str, Any] | None = None
    incident: dict[str, Any] | None = None
    memory_retained: bool = False
    notices: list[str] = field(default_factory=list)
    error: str | None = None


@dataclass
class FixProofWorkflowResult:
    ok: bool
    evaluation: FixProofEvaluation | None = None
    record: dict[str, Any] | None = None
    incident: dict[str, Any] | None = None
    memory_retained: bool = False
    notices: list[str] = field(default_factory=list)
    error: str | None = None


class IncidentService:
    def __init__(self, config: AppConfig, user: AuthUser) -> None:
        self._config = config
        self._user = user
        self.db = DBService(config, user)
        self.memory = MemoryService(config)
        self.ai = AIService(config)

    # ------------------------------------------------------------------
    # Create incident (ONLY after server-side redaction & confirmation)
    # ------------------------------------------------------------------
    def create_sanitized_incident(
        self,
        *,
        title: str,
        service: str,
        environment: str,
        severity: str,
        symptoms: str,
        redaction: RedactionResult,
        evidence_filename: str | None = None,
        evidence_type: str = "log_upload",
    ) -> dict[str, Any]:
        incident = self.db.create_incident(
            {
                "title": title,
                "service": service,
                "environment": environment,
                "severity": severity,
                "symptoms": symptoms,
                "sanitized_log_excerpt": redaction.sanitized_text or None,
                "redaction_summary": {
                    "counts": redaction.counts,
                    "total_redactions": redaction.total_redactions,
                    "truncated": redaction.truncated,
                },
            }
        )

        if redaction.sanitized_text.strip():
            self.db.add_evidence(
                incident_id=incident["id"],
                evidence_type=evidence_type,
                filename=evidence_filename,
                sanitized_content=redaction.sanitized_text,
                sha256_hash=redaction.sha256_hash,
                redaction_count=redaction.total_redactions,
            )

        self.db.log_audit(
            event_type="incident.created",
            entity_type="incident",
            entity_id=incident["id"],
            metadata={
                "incident_code": incident["incident_code"],
                "service": service,
                "environment": environment,
                "severity": severity,
                "total_redactions": redaction.total_redactions,
                "truncated": redaction.truncated,
            },
        )
        return incident

    # ------------------------------------------------------------------
    # Hindsight recall -> Groq diagnosis (open -> investigating)
    # ------------------------------------------------------------------
    def run_diagnosis(self, incident: dict[str, Any]) -> DiagnosisWorkflowResult:
        incident_id = incident["id"]
        service_tag = normalize_service_tag(str(incident["service"]))
        excerpt = str(incident.get("sanitized_log_excerpt") or "")
        recall_query = (
            f"{incident['title']} | service:{incident['service']} | "
            f"{incident['symptoms'][:300]} | {excerpt[:400]}"
        )

        notices: list[str] = []
        recall_res = self.memory.recall_similar_incidents(
            query=recall_query,
            service_tag=service_tag,
            max_tokens=2048,
        )

        recalled_items: list[MemoryItem] = []
        if recall_res.ok:
            recalled_items = recall_res.items
            self.db.log_audit(
                event_type="memory.recalled",
                entity_type="memory",
                entity_id=incident_id,
                metadata={
                    "incident_code": incident["incident_code"],
                    "matches": len(recalled_items),
                },
            )
        else:
            notices.append(recall_res.error or "Hindsight recall unavailable.")
            if recall_res.quota_exhausted:
                return DiagnosisWorkflowResult(
                    ok=False,
                    incident=incident,
                    recall_result=recall_res,
                    quota_exhausted=True,
                    error=recall_res.error,
                    notices=notices,
                )

        ai_res = self.ai.diagnose_incident(
            incident_code=str(incident["incident_code"]),
            title=str(incident["title"]),
            service=str(incident["service"]),
            environment=str(incident["environment"]),
            severity=str(incident["severity"]),
            symptoms=str(incident["symptoms"]),
            sanitized_log_excerpt=excerpt,
            recalled_memories=recalled_items,
        )

        if not ai_res.ok or ai_res.diagnosis is None:
            return DiagnosisWorkflowResult(
                ok=False,
                incident=incident,
                recall_result=recall_res,
                quota_exhausted=ai_res.quota_exhausted,
                error=ai_res.error or "Diagnosis failed.",
                notices=notices,
            )

        fields: dict[str, Any] = {"ai_diagnosis": ai_res.diagnosis.model_dump()}
        if incident["status"] == "open" and "investigating" in ALLOWED_TRANSITIONS["open"]:
            fields["status"] = "investigating"

        updated = self.db.update_incident(incident_id, fields)
        self.db.log_audit(
            event_type="incident.diagnosed",
            entity_type="incident",
            entity_id=incident_id,
            metadata={
                "incident_code": incident["incident_code"],
                "model": ai_res.diagnosis.model_used,
                "recalled_matches": len(recalled_items),
            },
        )

        return DiagnosisWorkflowResult(
            ok=True,
            incident=updated,
            diagnosis=ai_res.diagnosis,
            recall_result=recall_res,
            notices=notices,
        )

    # ------------------------------------------------------------------
    # Resolution attempt (retain failed & succeeded attempts in Hindsight)
    # ------------------------------------------------------------------
    def record_resolution_attempt(
        self,
        *,
        incident: dict[str, Any],
        action_taken: str,
        outcome: str,
        notes: str,
    ) -> AttemptWorkflowResult:
        attempt = self.db.add_attempt(
            incident_id=incident["id"],
            action_taken=action_taken.strip(),
            outcome=outcome,
            notes=notes.strip(),
        )

        notices: list[str] = []
        target_status: str | None = None
        if outcome == "succeeded" and incident["status"] in ("open", "investigating"):
            target_status = "pending_verification"
        elif outcome == "failed" and incident["status"] == "open":
            target_status = "investigating"

        updated_incident = incident
        if target_status:
            updated_incident = self.db.update_incident(
                incident["id"], {"status": target_status}
            )

        self.db.log_audit(
            event_type="attempt.recorded",
            entity_type="attempt",
            entity_id=attempt["id"],
            metadata={
                "incident_code": incident["incident_code"],
                "outcome": outcome,
            },
        )

        # Retain BOTH failed and succeeded resolution attempts in Hindsight.
        retained = False
        if outcome in ("failed", "succeeded"):
            service_tag = normalize_service_tag(str(incident["service"]))
            doc_id = f"{incident['id']}:attempt:{attempt['id']}"
            memory_text = (
                f"Incident {incident['incident_code']} ({incident['service']}, "
                f"env={incident['environment']}, severity={incident['severity']}): "
                f"{incident['title']}. "
                f"Symptoms: {str(incident['symptoms'])[:280]}. "
                f"Resolution attempt outcome: {outcome.upper()}. "
                f"Action taken: {action_taken.strip()}. "
                f"Notes: {notes.strip()[:400] or 'None'}."
            )
            mem_res = self.memory.retain_memory(
                content=memory_text,
                context=f"OpsMemory {outcome} resolution attempt",
                document_id=doc_id,
                tags=[
                    f"incident:{incident['incident_code']}",
                    f"service:{service_tag}",
                    f"env:{incident['environment']}",
                    f"severity:{incident['severity']}",
                    f"outcome:{outcome}",
                ],
                metadata={
                    "incident_code": str(incident["incident_code"]),
                    "service": str(incident["service"]),
                    "outcome": outcome,
                    "fixproof_verified": "false",
                },
            )
            if mem_res.ok:
                retained = True
                self.db.mark_attempt_retained(attempt["id"])
                self.db.log_audit(
                    event_type="memory.retained",
                    entity_type="memory",
                    entity_id=attempt["id"],
                    metadata={
                        "incident_code": incident["incident_code"],
                        "scope": "attempt",
                        "outcome": outcome,
                    },
                )
            elif mem_res.error:
                notices.append(mem_res.error)

        return AttemptWorkflowResult(
            ok=True,
            attempt=attempt,
            incident=updated_incident,
            memory_retained=retained,
            notices=notices,
        )

    # ------------------------------------------------------------------
    # FixProof evidence-supported verification
    # ------------------------------------------------------------------
    def submit_fixproof(
        self,
        *,
        incident: dict[str, Any],
        attempt: dict[str, Any] | None,
        verification_method: str,
        expected_condition: str,
        observed_result: str,
        redacted_evidence: RedactionResult,
        human_attested: bool,
        issue_persists: bool,
    ) -> FixProofWorkflowResult:
        evaluation = evaluate_fixproof(
            linked_attempt_outcome=(attempt.get("outcome") if attempt else None),
            verification_method=verification_method,
            expected_condition=expected_condition,
            observed_result=observed_result,
            sanitized_evidence=redacted_evidence.sanitized_text,
            human_attested=human_attested,
            issue_persists=issue_persists,
        )

        record = self.db.add_fixproof(
            {
                "incident_id": incident["id"],
                "attempt_id": attempt["id"] if attempt else None,
                "verification_method": verification_method,
                "expected_condition": expected_condition.strip(),
                "observed_result": observed_result.strip(),
                "evidence_excerpt": redacted_evidence.sanitized_text,
                "human_attested": bool(human_attested),
                "check_results": {
                    "checks": [c.model_dump() for c in evaluation.checks],
                    "missing_items": evaluation.missing_items,
                    "redaction_count": redacted_evidence.total_redactions,
                },
                "checks_passed": evaluation.checks_passed,
                "verification_status": evaluation.status,
            }
        )

        notices: list[str] = []
        updated_incident = incident
        retained = False
        service_tag = normalize_service_tag(str(incident["service"]))

        if evaluation.status == "verified":
            # Transition pending_verification -> resolved (DB trigger double-checks)
            updated_incident = self.db.update_incident(
                incident["id"], {"status": "resolved"}
            )
            self.db.log_audit(
                event_type="fixproof.verified",
                entity_type="fixproof",
                entity_id=record["id"],
                metadata={
                    "incident_code": incident["incident_code"],
                    "method": verification_method,
                    "label": "evidence_supported_verification",
                },
            )
            self.db.log_audit(
                event_type="incident.resolved",
                entity_type="incident",
                entity_id=incident["id"],
                metadata={"incident_code": incident["incident_code"]},
            )

            # Retain final evidence-supported verified resolution in Hindsight
            doc_id = f"{incident['id']}:resolution"
            action_summary = attempt["action_taken"] if attempt else "See incident record"
            memory_text = (
                f"RESOLVED (evidence-supported verification) — Incident {incident['incident_code']} "
                f"on {incident['service']} (env={incident['environment']}, severity={incident['severity']}): "
                f"{incident['title']}. "
                f"Verified fix action: {action_summary}. "
                f"Verification method: {verification_method}. "
                f"Expected condition: {expected_condition.strip()[:260]}. "
                f"Observed post-fix result: {observed_result.strip()[:260]}. "
                f"Note: Verified from submitted post-fix evidence and human attestation; "
                f"ongoing live monitoring still recommended."
            )
            mem_res = self.memory.retain_memory(
                content=memory_text,
                context="OpsMemory final evidence-supported verified resolution",
                document_id=doc_id,
                tags=[
                    f"incident:{incident['incident_code']}",
                    f"service:{service_tag}",
                    f"env:{incident['environment']}",
                    f"severity:{incident['severity']}",
                    "outcome:resolved",
                ],
                metadata={
                    "incident_code": str(incident["incident_code"]),
                    "service": str(incident["service"]),
                    "outcome": "resolved",
                    "fixproof_verified": "true",
                },
            )
            if mem_res.ok:
                retained = True
                updated_incident = self.db.update_incident(
                    incident["id"],
                    {
                        "memory_synced": True,
                        "hindsight_document_id": doc_id,
                    },
                )
                self.db.log_audit(
                    event_type="memory.retained",
                    entity_type="memory",
                    entity_id=record["id"],
                    metadata={
                        "incident_code": incident["incident_code"],
                        "scope": "resolution",
                        "outcome": "resolved",
                    },
                )
            elif mem_res.error:
                notices.append(mem_res.error)

        elif evaluation.status == "rejected":
            if incident["status"] == "pending_verification":
                updated_incident = self.db.update_incident(
                    incident["id"], {"status": "investigating"}
                )
            self.db.log_audit(
                event_type="fixproof.rejected",
                entity_type="fixproof",
                entity_id=record["id"],
                metadata={
                    "incident_code": incident["incident_code"],
                    "method": verification_method,
                },
            )
            doc_id = f"{incident['id']}:fixproof:{record['id']}"
            mem_res = self.memory.retain_memory(
                content=(
                    f"FIXPROOF REJECTED — Incident {incident['incident_code']} "
                    f"({incident['service']}): {incident['title']}. "
                    f"Issue persisted after attempted fix. "
                    f"Expected: {expected_condition.strip()[:220]}. "
                    f"Observed: {observed_result.strip()[:220]}."
                ),
                context="OpsMemory rejected FixProof verification",
                document_id=doc_id,
                tags=[
                    f"incident:{incident['incident_code']}",
                    f"service:{service_tag}",
                    "outcome:failed",
                ],
                metadata={
                    "incident_code": str(incident["incident_code"]),
                    "service": str(incident["service"]),
                    "outcome": "failed",
                    "fixproof_verified": "false",
                },
            )
            if mem_res.ok:
                retained = True
            elif mem_res.error:
                notices.append(mem_res.error)

        else:
            # Inconclusive: keep in pending_verification; do NOT retain as resolved
            self.db.log_audit(
                event_type="fixproof.inconclusive",
                entity_type="fixproof",
                entity_id=record["id"],
                metadata={
                    "incident_code": incident["incident_code"],
                    "missing_count": len(evaluation.missing_items),
                },
            )

        return FixProofWorkflowResult(
            ok=True,
            evaluation=evaluation,
            record=record,
            incident=updated_incident,
            memory_retained=retained,
            notices=notices,
        )
