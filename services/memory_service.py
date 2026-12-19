"""Persistent memory adapter over the official Hindsight Python SDK.

Uses ONLY verified synchronous hindsight_client methods:
  - client.recall(bank_id=..., query=..., budget=..., max_tokens=..., tags=..., tags_match=...)
  - client.retain(bank_id=..., content=..., context=..., timestamp=..., document_id=..., metadata=..., tags=...)
  - client.reflect(bank_id=..., query=..., budget=...)

Operational discipline:
  - HINDSIGHT_BASE_URL is loaded strictly from config/secrets (never hardcoded).
  - recall runs before Groq diagnosis.
  - retain runs for failed attempts, succeeded attempts, and final verified resolutions.
  - reflect runs ONLY on demand from the Patterns page.
  - If credits/quota are exhausted (HTTP 402/429 or quota errors), calls stop
    immediately with a clear message. Never switches to paid services.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from core.config import AppConfig

_QUOTA_MARKERS = (
    "402",
    "429",
    "quota",
    "credit",
    "exhausted",
    "insufficient",
    "rate limit",
    "payment required",
    "billing",
    "balance",
)


@dataclass
class MemoryItem:
    text: str
    memory_type: str = "memory"


@dataclass
class MemoryRecallResult:
    ok: bool
    items: list[MemoryItem] = field(default_factory=list)
    quota_exhausted: bool = False
    error: str | None = None


@dataclass
class MemoryRetainResult:
    ok: bool
    document_id: str | None = None
    quota_exhausted: bool = False
    error: str | None = None


@dataclass
class MemoryReflectResult:
    ok: bool
    text: str = ""
    based_on_count: int = 0
    quota_exhausted: bool = False
    error: str | None = None


def _is_quota_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code in (402, 429):
        return True
    msg = str(exc).lower()
    return any(marker in msg for marker in _QUOTA_MARKERS)


class MemoryService:
    def __init__(self, config: AppConfig) -> None:
        self._config = config
        self._client: Any | None = None

    def _get_client(self) -> Any:
        if self._client is None:
            from hindsight_client import Hindsight

            self._client = Hindsight(
                base_url=self._config.hindsight_base_url,
                api_key=self._config.hindsight_api_key,
                max_attempts=1,
            )
        return self._client

    def recall_similar_incidents(
        self,
        *,
        query: str,
        service_tag: str | None = None,
        max_tokens: int = 2048,
    ) -> MemoryRecallResult:
        """Retrieve relevant historical incidents, failed attempts, and fixes."""
        clean_query = query.strip()[:1200]
        if not clean_query:
            return MemoryRecallResult(ok=True, items=[])

        try:
            client = self._get_client()
            kwargs: dict[str, Any] = {
                "bank_id": self._config.hindsight_bank_id,
                "query": clean_query,
                "budget": "mid",
                "max_tokens": max_tokens,
            }
            if service_tag:
                kwargs["tags"] = [f"service:{service_tag}"]
                kwargs["tags_match"] = "any"

            response = client.recall(**kwargs)
            raw_results = getattr(response, "results", None) or []

            # If service-tagged lookup returned nothing, broaden once across the bank.
            if not raw_results and service_tag:
                kwargs.pop("tags", None)
                kwargs.pop("tags_match", None)
                response = client.recall(**kwargs)
                raw_results = getattr(response, "results", None) or []

            items: list[MemoryItem] = []
            for entry in raw_results:
                text = str(getattr(entry, "text", entry)).strip()
                mtype = str(getattr(entry, "type", "memory")).strip()
                if text:
                    items.append(MemoryItem(text=text, memory_type=mtype))

            return MemoryRecallResult(ok=True, items=items)
        except Exception as exc:
            if _is_quota_error(exc):
                return MemoryRecallResult(
                    ok=False,
                    quota_exhausted=True,
                    error=(
                        "Hindsight free allowance / credits appear exhausted or rate-limited. "
                        "Memory recall stopped immediately — no billing or paid fallback was triggered."
                    ),
                )
            return MemoryRecallResult(
                ok=False,
                error=f"Hindsight recall unavailable: {exc}",
            )

    def retain_memory(
        self,
        *,
        content: str,
        context: str,
        document_id: str,
        tags: list[str],
        metadata: dict[str, str] | None = None,
        timestamp: str | None = None,
    ) -> MemoryRetainResult:
        """Store a concise, already-redacted incident event in Hindsight."""
        clean_content = content.strip()[:4000]
        if not clean_content:
            return MemoryRetainResult(ok=False, error="Refusing to retain empty content.")

        ts = timestamp or datetime.now(timezone.utc).isoformat()
        try:
            client = self._get_client()
            client.retain(
                bank_id=self._config.hindsight_bank_id,
                content=clean_content,
                context=context,
                timestamp=ts,
                document_id=document_id,
                metadata=metadata or {},
                tags=tags,
            )
            return MemoryRetainResult(ok=True, document_id=document_id)
        except Exception as exc:
            if _is_quota_error(exc):
                return MemoryRetainResult(
                    ok=False,
                    quota_exhausted=True,
                    error=(
                        "Hindsight free allowance / credits appear exhausted or rate-limited. "
                        "Memory retain stopped immediately; the record remains safely saved in Supabase."
                    ),
                )
            return MemoryRetainResult(
                ok=False,
                error=f"Hindsight retain unavailable (record saved in Supabase): {exc}",
            )

    def reflect_patterns(self, *, query: str) -> MemoryReflectResult:
        """Run on-demand pattern reflection (Patterns page ONLY, budget='low')."""
        try:
            client = self._get_client()
            response = client.reflect(
                bank_id=self._config.hindsight_bank_id,
                query=query.strip()[:1200],
                budget="low",
            )
            text = str(getattr(response, "text", "") or "").strip()
            based_on = getattr(response, "based_on", None) or []
            based_count = len(based_on) if isinstance(based_on, (list, tuple, dict)) else 0
            if not text:
                text = "Hindsight did not return enough accumulated incident memory yet to synthesize patterns."
            return MemoryReflectResult(ok=True, text=text, based_on_count=based_count)
        except Exception as exc:
            if _is_quota_error(exc):
                return MemoryReflectResult(
                    ok=False,
                    quota_exhausted=True,
                    error=(
                        "Hindsight free allowance / credits appear exhausted or rate-limited. "
                        "Pattern reflection stopped immediately — no billing or paid fallback was triggered."
                    ),
                )
            return MemoryReflectResult(
                ok=False,
                error=f"Hindsight reflect unavailable: {exc}",
            )
