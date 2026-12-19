"""Server-side, in-memory secret and PII redaction for OpsMemory.

IMPORTANT TRUST BOUNDARY:
When deployed on Streamlit (including Community Cloud), uploaded files and
pasted text travel over HTTPS to the Streamlit application server FIRST.
This module redacts secrets in memory BEFORE anything is stored in Supabase
or transmitted to Groq or Hindsight. Raw logs are never written to disk.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from core.models import RedactionResult

MAX_LOG_LINES = 500
MAX_LOG_CHARS = 24_000

# Ordered from most specific (multi-line blocks / structured tokens) to general.
_REDACTION_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "private_key_block",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
            re.DOTALL,
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        "connection_uri_credentials",
        re.compile(
            r"\b([a-z][a-z0-9+\-.]*://)([^:\s/@]+):([^@\s/]+)@",
            re.IGNORECASE,
        ),
        r"\1[REDACTED_USER]:[REDACTED_PASSWORD]@",
    ),
    (
        "bearer_header",
        re.compile(
            r"(?i)(authorization\s*[:=]\s*bearer\s+)([A-Za-z0-9\-._~+/=]{8,})",
        ),
        r"\1[REDACTED_BEARER_TOKEN]",
    ),
    (
        "basic_auth_header",
        re.compile(
            r"(?i)(authorization\s*[:=]\s*basic\s+)([A-Za-z0-9+/=]{8,})",
        ),
        r"\1[REDACTED_BASIC_AUTH]",
    ),
    (
        "cookie_header",
        re.compile(r"(?i)((?:set-)?cookie\s*:\s*)([^\r\n]+)"),
        r"\1[REDACTED_COOKIE]",
    ),
    (
        "jwt_token",
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        "[REDACTED_JWT]",
    ),
    (
        "api_key_prefix",
        re.compile(
            r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9_-]{16,}|hsk_[A-Za-z0-9_-]{12,}"
            r"|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
            r"|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{20,})\b"
        ),
        "[REDACTED_API_KEY]",
    ),
    (
        "key_value_secret",
        re.compile(
            r"(?i)(['\"]?(?:api[_-]?key|secret|password|passwd|pwd|access[_-]?token"
            r"|refresh[_-]?token|auth[_-]?token|client[_-]?secret|session[_-]?id"
            r"|private[_-]?key|x-api-key|supabase[_-]?key)['\"]?\s*[:=]\s*)"
            r"(['\"]?)(?!\[REDACTED_)([^\s'\",;}\]]{4,})\2"
        ),
        r"\1\2[REDACTED_SECRET]\2",
    ),
    (
        "email_address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (
        "ipv4_address",
        re.compile(
            r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
        ),
        "[REDACTED_IP]",
    ),
]

# Standalone long tokens evaluated by Shannon entropy to catch unknown secrets.
_CANDIDATE_TOKEN_RE = re.compile(r"\b[A-Za-z0-9+/=_-]{28,}\b")


def _shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _is_high_entropy_secret(token: str) -> bool:
    if token.startswith("[REDACTED_"):
        return False
    # Skip UUIDs and pure hex timestamps/hashes only if uniform? Keep UUIDs readable.
    if re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
        token,
    ):
        return False
    has_digit = any(ch.isdigit() for ch in token)
    has_alpha = any(ch.isalpha() for ch in token)
    has_upper = any(ch.isupper() for ch in token)
    has_lower = any(ch.islower() for ch in token)
    entropy = _shannon_entropy(token)
    return entropy >= 4.2 and has_digit and has_alpha and (has_upper or has_lower)


def redact_text(
    raw_text: str,
    *,
    max_lines: int = MAX_LOG_LINES,
    max_chars: int = MAX_LOG_CHARS,
) -> RedactionResult:
    """Redact secrets and PII from text in memory and return summary counts."""
    if not raw_text:
        return RedactionResult(sanitized_text="", sha256_hash=hashlib.sha256(b"").hexdigest())

    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    original_lines = len(lines)
    truncated = False

    if len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True

    working = "\n".join(lines)
    if len(working) > max_chars:
        working = working[:max_chars]
        truncated = True

    counts: dict[str, int] = {}

    for name, pattern, replacement in _REDACTION_PATTERNS:
        working, n = pattern.subn(replacement, working)
        if n > 0:
            counts[name] = counts.get(name, 0) + n

    # Entropy pass for unlabeled high-entropy tokens
    entropy_hits = 0

    def _replace_entropy(match: re.Match[str]) -> str:
        nonlocal entropy_hits
        token = match.group(0)
        if _is_high_entropy_secret(token):
            entropy_hits += 1
            return "[REDACTED_HIGH_ENTROPY]"
        return token

    working = _CANDIDATE_TOKEN_RE.sub(_replace_entropy, working)
    if entropy_hits > 0:
        counts["high_entropy_token"] = entropy_hits

    kept_lines = len(working.split("\n"))
    digest = hashlib.sha256(working.encode("utf-8", errors="replace")).hexdigest()

    return RedactionResult(
        sanitized_text=working,
        counts=counts,
        total_redactions=sum(counts.values()),
        truncated=truncated,
        original_lines=original_lines,
        kept_lines=kept_lines,
        sha256_hash=digest,
    )


def format_redaction_summary(counts: dict[str, int]) -> str:
    """Return a clean human-readable summary without exposing original secrets."""
    if not counts:
        return "No obvious secret patterns detected. Please still review the excerpt carefully."
    labels = {
        "private_key_block": "private key block",
        "connection_uri_credentials": "URI credential",
        "bearer_header": "Bearer token",
        "basic_auth_header": "Basic auth header",
        "cookie_header": "Cookie header",
        "jwt_token": "JWT",
        "api_key_prefix": "API key",
        "key_value_secret": "key/value secret",
        "email_address": "email address",
        "ipv4_address": "IPv4 address",
        "high_entropy_token": "high-entropy token",
    }
    parts = [
        f"{count} {labels.get(k, k)}{'s' if count != 1 else ''}"
        for k, count in counts.items()
    ]
    return "Redacted: " + ", ".join(parts) + "."
