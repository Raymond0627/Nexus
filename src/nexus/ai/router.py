"""AI routing, budget control, and news analysis."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from nexus.ai.providers.deepseek import DeepSeekClient
from nexus.ai.providers.openai_compatible import AIProviderError
from nexus.ai.providers.opencode_go import OpenCodeGoClient
from nexus.core.settings import Settings, get_secrets
from nexus.storage.db import Database
from nexus.storage.models import AICallLog

logger = logging.getLogger(__name__)

PROMPT_VERSION = "news-v1"
PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
REQUIRED_KEYS = {
    "category",
    "affected_assets",
    "direction",
    "impact_horizon",
    "confidence",
    "key_facts",
    "interpretation",
    "uncertainties",
    "source_quality",
}


def _today_start() -> datetime:
    now = datetime.now(UTC)
    return datetime.combine(now.date(), time.min, tzinfo=UTC)


class AIBudget:
    """Per-day call budget persisted in SQLite."""

    def __init__(self, database: Database, max_calls: int) -> None:
        self.database = database
        self.max_calls = max(0, int(max_calls))

    def used_today(self) -> int:
        with self.database.session() as session:
            return int(
                session.scalar(
                    select(func.count())
                    .select_from(AICallLog)
                    .where(AICallLog.created_at >= _today_start())
                )
                or 0
            )

    def can_call(self) -> bool:
        return self.max_calls > 0 and self.used_today() < self.max_calls


def build_ai_client(settings: Settings):
    """Create the configured provider client, or return None when disabled."""
    ai = settings.ai
    if not ai.enabled:
        return None
    secrets = get_secrets()
    if ai.provider == "opencode_go":
        key = secrets.opencode_go_api_key
        base_url = secrets.opencode_go_base_url or ai.opencode_go_base_url
        if key and base_url:
            return OpenCodeGoClient(
                key.get_secret_value(),
                base_url=base_url,
                model=ai.model,
                variant=ai.variant or None,
            )
        logger.info("OpenCode Go selected but key/base URL is missing; AI disabled")
        return None
    if ai.provider == "deepseek" and secrets.deepseek_api_key:
        return DeepSeekClient(
            secrets.deepseek_api_key.get_secret_value(),
            base_url=ai.deepseek_base_url,
            model=ai.deepseek_model,
        )
    return None


def record_ai_call(
    database: Database,
    *,
    provider: str,
    model: str,
    event_id: str | None,
    status: str,
    prompt_version: str,
    latency_ms: int,
    usage: dict[str, Any] | None,
    error: str | None = None,
) -> None:
    total_tokens = 0
    if usage:
        total_tokens = int(
            usage.get("total_tokens")
            or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
        )
    with database.session() as session:
        session.add(
            AICallLog(
                provider=provider,
                model=model,
                event_id=event_id,
                status=status,
                prompt_version=prompt_version,
                latency_ms=latency_ms,
                total_tokens=total_tokens,
                error=(error or "")[:500] or None,
            )
        )


class NewsAIAnalyzer:
    """Select a provider, enforce budget, and return validated JSON analysis."""

    def __init__(self, settings: Settings, database: Database) -> None:
        self.settings = settings
        self.database = database
        self.budget = AIBudget(database, settings.ai.max_event_calls)
        self.client = build_ai_client(settings)
        self.system_prompt = (PROMPT_DIR / "news_v1_system.txt").read_text(encoding="utf-8")
        self.user_template = (PROMPT_DIR / "news_v1_user.txt").read_text(encoding="utf-8")
        self._last_error: str | None = None

    @property
    def enabled(self) -> bool:
        return self.client is not None and self.settings.ai.enabled and self.budget.max_calls > 0

    @property
    def model_identifier(self) -> str | None:
        return getattr(self.client, "model_identifier", None) if self.client else None

    @property
    def provider_name(self) -> str | None:
        return getattr(self.client, "provider_name", None) if self.client else None

    @property
    def last_error(self) -> str | None:
        return self._last_error

    def _log_call(
        self,
        *,
        event_id: str,
        status: str,
        latency_ms: int,
        usage: dict[str, Any] | None,
        error: str | None = None,
    ) -> None:
        record_ai_call(
            self.database,
            provider=self.provider_name or "",
            model=self.model_identifier or "",
            event_id=event_id,
            status=status,
            prompt_version=PROMPT_VERSION,
            latency_ms=latency_ms,
            usage=usage,
            error=error,
        )

    def analyze(self, draft, *, force: bool = False) -> dict[str, Any] | None:  # noqa: ANN001
        if not self.enabled or self.client is None:
            return None
        if not force and self.settings.ai.high_impact_only and not draft.is_high_impact:
            return None
        if not self.budget.can_call():
            self._last_error = "daily AI call budget exhausted"
            logger.info("AI budget exhausted; skipping %s", draft.event_id)
            return None

        user_prompt = (
            self.user_template.replace("{title}", draft.title)
            .replace("{source}", draft.source)
            .replace("{tier}", draft.source_tier)
            .replace("{published_at}", draft.published_at.isoformat())
            .replace("{category}", draft.category)
            .replace("{assets}", ", ".join(draft.assets))
            .replace("{summary}", draft.summary)
        )
        try:
            analysis = self.client.chat_json(
                system_prompt=self.system_prompt,
                user_prompt=user_prompt,
                required_keys=REQUIRED_KEYS if self.settings.ai.require_json_schema else None,
                max_tokens=1800,
                temperature=0.1,
            )
            self._validate(analysis)
        except (AIProviderError, ValueError, TypeError) as exc:
            self._last_error = str(exc)
            self._log_call(
                event_id=draft.event_id,
                status="failed",
                latency_ms=getattr(self.client, "last_latency_ms", 0),
                usage=getattr(self.client, "last_usage", {}),
                error=str(exc),
            )
            logger.warning("AI analysis failed for %s: %s", draft.event_id, exc)
            return None

        self._log_call(
            event_id=draft.event_id,
            status="ok",
            latency_ms=getattr(self.client, "last_latency_ms", 0),
            usage=getattr(self.client, "last_usage", {}),
        )
        return analysis

    @staticmethod
    def _validate(analysis: dict[str, Any]) -> None:
        if not isinstance(analysis, dict):
            raise ValueError("AI analysis must be an object")
        missing = REQUIRED_KEYS - set(analysis)
        if missing:
            raise ValueError(f"AI analysis missing keys: {sorted(missing)}")
        direction = str(analysis.get("direction", "")).lower()
        if direction not in {"bullish", "bearish", "neutral", "unknown"}:
            raise ValueError("AI direction is invalid")
        try:
            confidence = float(analysis.get("confidence", 0))
        except (TypeError, ValueError) as exc:
            raise ValueError("AI confidence is not numeric") from exc
        if not 0 <= confidence <= 1:
            raise ValueError("AI confidence must be between 0 and 1")
        if not isinstance(analysis.get("affected_assets"), list):
            raise ValueError("AI affected_assets must be a list")
        if not isinstance(analysis.get("key_facts"), list):
            raise ValueError("AI key_facts must be a list")
        # Keep the JSON serialisable and bounded.
        analysis["confidence"] = confidence
        analysis["prompt_version"] = PROMPT_VERSION
        json.dumps(analysis, default=str)
