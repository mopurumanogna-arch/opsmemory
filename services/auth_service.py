"""Authentication service for OpsMemory (single demo workspace).

Public self-registration is intentionally disabled for the hackathon MVP.
Use the pre-created engineer account configured in Supabase Auth.
Session tokens are kept strictly inside st.session_state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import streamlit as st
from supabase import Client, create_client

from core.config import AppConfig

SESSION_KEY = "auth_session"


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str
    display_name: str
    role: str
    access_token: str
    refresh_token: str


def _new_anon_client(config: AppConfig) -> Client:
    return create_client(config.supabase_url, config.supabase_anon_key)


def get_scoped_client(config: AppConfig, user: AuthUser) -> Client:
    """Create a Supabase client scoped to the signed-in user's JWT for RLS."""
    client = _new_anon_client(config)
    client.postgrest.auth(user.access_token)
    return client


def get_current_user(config: AppConfig) -> AuthUser | None:
    """Return the active AuthUser from session state, or None if signed out."""
    raw = st.session_state.get(SESSION_KEY)
    if not isinstance(raw, dict):
        return None
    required = ("id", "email", "display_name", "role", "access_token", "refresh_token")
    if not all(raw.get(k) for k in required):
        return None
    return AuthUser(**{k: str(raw[k]) for k in required})


def _fetch_profile(client: Client, user_id: str, email: str) -> tuple[str, str]:
    fallback_name = email.split("@", 1)[0] if "@" in email else "Engineer"
    try:
        res = (
            client.table("profiles")
            .select("display_name, role")
            .eq("id", user_id)
            .single()
            .execute()
        )
        data: dict[str, Any] = res.data or {}
        name = str(data.get("display_name") or fallback_name)
        role = str(data.get("role") or "viewer")
        return name, role
    except Exception:
        return fallback_name, "viewer"


def sign_in(config: AppConfig, email: str, password: str) -> tuple[AuthUser | None, str | None]:
    """Authenticate via Supabase Auth using a pre-created account."""
    clean_email = email.strip().lower()
    if not clean_email or not password:
        return None, "Please enter both email and password."

    client = _new_anon_client(config)
    try:
        auth_res = client.auth.sign_in_with_password(
            {"email": clean_email, "password": password}
        )
    except Exception:
        # Generic message so account existence is never leaked.
        return None, "Sign-in failed. Verify your email and password and try again."

    session = getattr(auth_res, "session", None)
    user = getattr(auth_res, "user", None)
    if session is None or user is None:
        return None, "Sign-in did not return an active session."

    client.postgrest.auth(session.access_token)
    display_name, role = _fetch_profile(client, user.id, user.email or clean_email)

    auth_user = AuthUser(
        id=str(user.id),
        email=str(user.email or clean_email),
        display_name=display_name,
        role=role,
        access_token=str(session.access_token),
        refresh_token=str(session.refresh_token),
    )

    st.session_state[SESSION_KEY] = {
        "id": auth_user.id,
        "email": auth_user.email,
        "display_name": auth_user.display_name,
        "role": auth_user.role,
        "access_token": auth_user.access_token,
        "refresh_token": auth_user.refresh_token,
    }

    # Best-effort audit entry for sign-in (only succeeds for engineer/admin per RLS).
    if role in ("engineer", "admin"):
        try:
            client.table("audit_events").insert(
                {
                    "actor_id": auth_user.id,
                    "actor_email": auth_user.email,
                    "event_type": "auth.login",
                    "entity_type": "auth",
                    "entity_id": auth_user.id,
                    "metadata": {"role": role},
                }
            ).execute()
        except Exception:
            pass

    return auth_user, None


def sign_out(config: AppConfig) -> None:
    """Clear user session state and revoke session on Supabase if possible."""
    user = get_current_user(config)
    if user is not None:
        try:
            client = get_scoped_client(config, user)
            client.auth.sign_out()
        except Exception:
            pass

    # Clear sensitive/session-scoped state completely while preserving theme choice.
    theme_mode = st.session_state.get("theme_mode", "light")
    st.session_state.clear()
    st.session_state["theme_mode"] = theme_mode


def can_write(user: AuthUser | None) -> bool:
    return bool(user and user.role in ("engineer", "admin"))
