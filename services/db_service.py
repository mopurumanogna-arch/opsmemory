"""Supabase PostgreSQL data access service (system of record).

All operations run through the signed-in user's RLS-scoped Supabase client.
Never stores raw/unredacted logs or secrets.
"""

from __future__ import annotations

from typing import Any

from core.config import AppConfig
from services.auth_service import AuthUser, get_scoped_client


class DatabaseError(RuntimeError):
    """Raised when a Supabase query fails."""


def _wrap_error(action: str, exc: Exception) -> DatabaseError:
    msg = str(exc)
    if "FixProof verification" in msg:
        return DatabaseError(
            "Database policy blocked resolution: an evidence-supported FixProof "
            "verification record is required before marking an incident resolved."
        )
    if "Role changes are restricted" in msg:
        return DatabaseError("Role changes are restricted to administrators.")
    return DatabaseError(f"Database error during {action}: {msg}")


class DBService:
    def __init__(self, config: AppConfig, user: AuthUser) -> None:
        self._client = get_scoped_client(config, user)
        self._user = user

    # ------------------------------------------------------------------
    # Audit (append-only)
    # ------------------------------------------------------------------
    def log_audit(
        self,
        *,
        event_type: str,
        entity_type: str,
        entity_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self._user.role not in ("engineer", "admin"):
            return
        payload: dict[str, Any] = {
            "actor_id": self._user.id,
            "actor_email": self._user.email,
            "event_type": event_type,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "metadata": metadata or {},
        }
        try:
            self._client.table("audit_events").insert(payload).execute()
        except Exception:
            # Never break the core user workflow if secondary audit write fails transiently.
            pass

    def list_audit_events(self, limit: int = 100) -> list[dict[str, Any]]:
        try:
            res = (
                self._client.table("audit_events")
                .select("*")
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            return list(res.data or [])
        except Exception as exc:
            raise _wrap_error("listing audit events", exc) from exc

    # ------------------------------------------------------------------
    # Incidents
    # ------------------------------------------------------------------
    def create_incident(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = {
            **payload,
            "status": "open",
            "created_by": self._user.id,
            "assigned_to": self._user.id,
        }
        try:
            res = self._client.table("incidents").insert(record).execute()
            rows = res.data or []
            if not rows:
                raise DatabaseError("Incident insert returned no row.")
            return dict(rows[0])
        except DatabaseError:
            raise
        except Exception as exc:
            raise _wrap_error("creating incident", exc) from exc

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        try:
            res = (
                self._client.table("incidents")
                .select("*")
                .eq("id", incident_id)
                .limit(1)
                .execute()
            )
            rows = res.data or []
            return dict(rows[0]) if rows else None
        except Exception as exc:
            raise _wrap_error("fetching incident", exc) from exc

    def update_incident(self, incident_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        try:
            res = (
                self._client.table("incidents")
                .update(fields)
                .eq("id", incident_id)
                .execute()
            )
            rows = res.data or []
            if not rows:
                raise DatabaseError("Incident update returned no row.")
            return dict(rows[0])
        except DatabaseError:
            raise
        except Exception as exc:
            raise _wrap_error("updating incident", exc) from exc

    def list_incidents(
        self,
        *,
        statuses: list[str] | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        try:
            query = (
                self._client.table("incidents")
                .select("*")
                .order("updated_at", desc=True)
                .limit(limit)
            )
            if statuses:
                query = query.in_("status", statuses)
            res = query.execute()
            rows = [dict(r) for r in (res.data or [])]
        except Exception as exc:
            raise _wrap_error("listing incidents", exc) from exc

        if search and search.strip():
            term = search.strip().lower()
            rows = [
                r
                for r in rows
                if term in str(r.get("incident_code", "")).lower()
                or term in str(r.get("title", "")).lower()
                or term in str(r.get("service", "")).lower()
                or term in str(r.get("symptoms", "")).lower()
            ]
        return rows

    # ------------------------------------------------------------------
    # Evidence (sanitized excerpts only)
    # ------------------------------------------------------------------
    def add_evidence(
        self,
        *,
        incident_id: str,
        evidence_type: str,
        filename: str | None,
        sanitized_content: str,
        sha256_hash: str,
        redaction_count: int,
    ) -> dict[str, Any]:
        payload = {
            "incident_id": incident_id,
            "evidence_type": evidence_type,
            "filename": filename,
            "sanitized_content": sanitized_content,
            "sha256_hash": sha256_hash,
            "redaction_count": redaction_count,
            "uploaded_by": self._user.id,
        }
        try:
            res = self._client.table("incident_evidence").insert(payload).execute()
            rows = res.data or []
            return dict(rows[0]) if rows else payload
        except Exception as exc:
            raise _wrap_error("saving sanitized evidence", exc) from exc

    def list_evidence(self, incident_id: str) -> list[dict[str, Any]]:
        try:
            res = (
                self._client.table("incident_evidence")
                .select("*")
                .eq("incident_id", incident_id)
                .order("created_at", desc=True)
                .execute()
            )
            return [dict(r) for r in (res.data or [])]
        except Exception as exc:
            raise _wrap_error("listing evidence", exc) from exc

    # ------------------------------------------------------------------
    # Resolution Attempts
    # ------------------------------------------------------------------
    def add_attempt(
        self,
        *,
        incident_id: str,
        action_taken: str,
        outcome: str,
        notes: str,
    ) -> dict[str, Any]:
        payload = {
            "incident_id": incident_id,
            "action_taken": action_taken,
            "outcome": outcome,
            "notes": notes,
            "memory_retained": False,
            "attempted_by": self._user.id,
        }
        try:
            res = self._client.table("resolution_attempts").insert(payload).execute()
            rows = res.data or []
            if not rows:
                raise DatabaseError("Resolution attempt insert returned no row.")
            return dict(rows[0])
        except DatabaseError:
            raise
        except Exception as exc:
            raise _wrap_error("recording resolution attempt", exc) from exc

    def mark_attempt_retained(self, attempt_id: str) -> None:
        try:
            self._client.table("resolution_attempts").update(
                {"memory_retained": True}
            ).eq("id", attempt_id).execute()
        except Exception:
            pass

    def list_attempts(self, incident_id: str) -> list[dict[str, Any]]:
        try:
            res = (
                self._client.table("resolution_attempts")
                .select("*")
                .eq("incident_id", incident_id)
                .order("created_at", desc=True)
                .execute()
            )
            return [dict(r) for r in (res.data or [])]
        except Exception as exc:
            raise _wrap_error("listing resolution attempts", exc) from exc

    # ------------------------------------------------------------------
    # FixProof Verifications
    # ------------------------------------------------------------------
    def add_fixproof(self, payload: dict[str, Any]) -> dict[str, Any]:
        record = {**payload, "verified_by": self._user.id}
        try:
            res = self._client.table("fixproof_verifications").insert(record).execute()
            rows = res.data or []
            if not rows:
                raise DatabaseError("FixProof insert returned no row.")
            return dict(rows[0])
        except DatabaseError:
            raise
        except Exception as exc:
            raise _wrap_error("recording FixProof verification", exc) from exc

    def list_fixproofs(self, incident_id: str) -> list[dict[str, Any]]:
        try:
            res = (
                self._client.table("fixproof_verifications")
                .select("*")
                .eq("incident_id", incident_id)
                .order("verified_at", desc=True)
                .execute()
            )
            return [dict(r) for r in (res.data or [])]
        except Exception as exc:
            raise _wrap_error("listing FixProof verifications", exc) from exc
