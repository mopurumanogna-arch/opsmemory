"""Strict configuration loader for OpsMemory.

Reads settings from Streamlit secrets (st.secrets) or environment variables.
Deliberately avoids hardcoded Hindsight endpoints or assumed-free Groq model
defaults so operators explicitly verify their free-tier configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

import streamlit as st

REQUIRED_KEYS = (
    "SUPABASE_URL",
    "SUPABASE_ANON_KEY",
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "HINDSIGHT_BASE_URL",
    "HINDSIGHT_API_KEY",
    "HINDSIGHT_BANK_ID",
)

PLACEHOLDER_MARKERS = (
    "YOUR_",
    "SET_AFTER_",
    "SET_FROM_",
    "REPLACE_ME",
)


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or still uses placeholders."""


@dataclass(frozen=True)
class AppConfig:
    supabase_url: str
    supabase_anon_key: str
    groq_api_key: str
    groq_model: str
    hindsight_base_url: str
    hindsight_api_key: str
    hindsight_bank_id: str
    max_diagnosis_calls_per_session: int = 10
    max_reflect_calls_per_session: int = 3


def _get_raw_value(key: str, secrets: Mapping[str, object]) -> str:
    if key in secrets and secrets[key] is not None:
        return str(secrets[key]).strip()
    return os.environ.get(key, "").strip()


def _is_placeholder(value: str) -> bool:
    upper = value.upper()
    return any(marker in upper for marker in PLACEHOLDER_MARKERS)


def _get_positive_int(
    key: str, secrets: Mapping[str, object], default: int
) -> int:
    raw = _get_raw_value(key, secrets)
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def load_config() -> AppConfig:
    """Load and validate all required secrets without exposing secret values."""
    try:
        secrets: Mapping[str, object] = dict(st.secrets)
    except Exception:
        secrets = {}

    missing: list[str] = []
    values: dict[str, str] = {}

    for key in REQUIRED_KEYS:
        val = _get_raw_value(key, secrets)
        if not val or _is_placeholder(val):
            missing.append(key)
        else:
            values[key] = val

    if missing:
        raise ConfigError(
            "Missing or placeholder configuration keys: "
            + ", ".join(missing)
            + ". Populate .streamlit/secrets.toml (local) or Streamlit Cloud "
            "Secrets before running OpsMemory."
        )

    base_url = values["HINDSIGHT_BASE_URL"].rstrip("/")
    if not (base_url.startswith("https://") or base_url.startswith("http://")):
        raise ConfigError(
            "HINDSIGHT_BASE_URL must start with https:// (or http:// for local self-host)."
        )

    return AppConfig(
        supabase_url=values["SUPABASE_URL"].rstrip("/"),
        supabase_anon_key=values["SUPABASE_ANON_KEY"],
        groq_api_key=values["GROQ_API_KEY"],
        groq_model=values["GROQ_MODEL"],
        hindsight_base_url=base_url,
        hindsight_api_key=values["HINDSIGHT_API_KEY"],
        hindsight_bank_id=values["HINDSIGHT_BANK_ID"],
        max_diagnosis_calls_per_session=_get_positive_int(
            "MAX_DIAGNOSIS_CALLS_PER_SESSION", secrets, 10
        ),
        max_reflect_calls_per_session=_get_positive_int(
            "MAX_REFLECT_CALLS_PER_SESSION", secrets, 3
        ),
    )


def get_missing_keys() -> list[str]:
    """Return missing/placeholder key names for safe UI setup guidance."""
    try:
        secrets: Mapping[str, object] = dict(st.secrets)
    except Exception:
        secrets = {}

    missing: list[str] = []
    for key in REQUIRED_KEYS:
        val = _get_raw_value(key, secrets)
        if not val or _is_placeholder(val):
            missing.append(key)
    return missing
