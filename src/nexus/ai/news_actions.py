"""On-demand AI actions for stored news events: analysis and translation."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from nexus.ai.providers.openai_compatible import AIProviderError
from nexus.ai.router import (
    PROMPT_VERSION,
    AIBudget,
    NewsAIAnalyzer,
    build_ai_client,
    record_ai_call,
)
from nexus.core.settings import Settings
from nexus.ingestion.news import NewsDraft
from nexus.storage.db import Database
from nexus.storage.models import NewsEvent

TRANSLATE_VERSION = "translate-v1"
_TRANSLATE_SYSTEM = """You are a precise crypto financial-news translator.
Translate the supplied headline and summary into clear English.
Preserve names, tickers, numbers, dates, and claims exactly. Do not add facts.
Return JSON only with these keys: detected_language (ISO 639-1),
title_en (string), summary_en (string)."""
_TRANSLATE_REQUIRED = {"detected_language", "title_en", "summary_en"}


class NewsAIError(RuntimeError):
    """Raised when an on-demand AI action cannot run."""


def detect_language(text: str) -> str:
    """Small dependency-free script heuristic for UI affordances."""
    samples = [char for char in text if not char.isspace()]
    if not samples:
        return "en"
    counts = {
        "ja": 0,
        "ko": 0,
        "zh": 0,
        "ru": 0,
        "ar": 0,
        "th": 0,
        "hi": 0,
    }
    for char in samples:
        code = ord(char)
        if 0x3040 <= code <= 0x30FF:
            counts["ja"] += 1
        elif 0xAC00 <= code <= 0xD7AF:
            counts["ko"] += 1
        elif 0x4E00 <= code <= 0x9FFF:
            counts["zh"] += 1
        elif 0x0400 <= code <= 0x04FF:
            counts["ru"] += 1
        elif 0x0600 <= code <= 0x06FF:
            counts["ar"] += 1
        elif 0x0E00 <= code <= 0x0E7F:
            counts["th"] += 1
        elif 0x0900 <= code <= 0x097F:
            counts["hi"] += 1
    best = max(counts, key=counts.get)
    if counts[best] >= 2:
        return best
    return "en"


def draft_from_event(event: NewsEvent, assets: list[str]) -> NewsDraft:
    return NewsDraft(
        event_id=event.event_id,
        source=event.source,
        source_tier=event.source_tier,
        url=event.url,
        canonical_url=event.canonical_url,
        title=event.title,
        summary=event.summary,
        published_at=event.published_at,
        collected_at=event.collected_at,
        text_hash=event.text_hash,
        category=event.category,
        credibility=event.credibility,
        direction=event.direction,
        impact_horizon=event.impact_horizon,
        confidence=event.confidence,
        is_high_impact=event.is_high_impact,
        assets=assets,
        cluster_id=event.cluster_id,
    )


def analyze_event(
    settings: Settings,
    database: Database,
    event_id: str,
    assets: list[str],
) -> dict[str, Any]:
    with database.session() as session:
        event = session.get(NewsEvent, event_id)
        if event is None:
            raise NewsAIError(f"Unknown news event: {event_id}")
        draft = draft_from_event(event, assets)
    analyzer = NewsAIAnalyzer(settings, database)
    if not analyzer.enabled:
        raise NewsAIError("AI is not configured or the daily budget is exhausted")
    if not analyzer.budget.can_call():
        raise NewsAIError("Daily AI call budget exhausted")
    analysis = analyzer.analyze(draft, force=True)
    if analysis is None:
        raise NewsAIError(analyzer.last_error or "AI analysis failed")
    with database.session() as session:
        event = session.get(NewsEvent, event_id)
        if event is None:
            raise NewsAIError(f"Unknown news event: {event_id}")
        event.analysis_status = "ai"
        event.analysis_json = json.dumps(analysis, default=str)
        event.model = analyzer.model_identifier
        event.prompt_version = str(analysis.get("prompt_version") or PROMPT_VERSION)
    return analysis


def translate_event(
    settings: Settings,
    database: Database,
    event_id: str,
) -> dict[str, Any]:
    with database.session() as session:
        event = session.get(NewsEvent, event_id)
        if event is None:
            raise NewsAIError(f"Unknown news event: {event_id}")
        if event.translation_json:
            try:
                existing = json.loads(event.translation_json)
                if isinstance(existing, dict):
                    return existing
            except (TypeError, ValueError):
                pass
        title = event.title
        summary = event.summary
        language = detect_language(f"{title} {summary}")

    if language == "en":
        translation = {
            "detected_language": "en",
            "title_en": title,
            "summary_en": summary,
            "model": "none",
            "prompt_version": TRANSLATE_VERSION,
            "generated_at": datetime.now(UTC).isoformat(),
            "unchanged": True,
        }
        with database.session() as session:
            event = session.get(NewsEvent, event_id)
            if event is not None:
                event.translation_json = json.dumps(translation, default=str)
        return translation

    budget = AIBudget(database, settings.ai.max_event_calls)
    if not budget.can_call():
        raise NewsAIError("Daily AI call budget exhausted")
    client = build_ai_client(settings)
    if client is None:
        raise NewsAIError("AI is not configured")
    user_prompt = f"Title: {title}\nSummary: {summary}"
    try:
        result = client.chat_json(
            system_prompt=_TRANSLATE_SYSTEM,
            user_prompt=user_prompt,
            required_keys=_TRANSLATE_REQUIRED,
            max_tokens=1600,
            temperature=0.0,
        )
    except (AIProviderError, ValueError, TypeError) as exc:
        record_ai_call(
            database,
            provider=getattr(client, "provider_name", ""),
            model=getattr(client, "model_identifier", ""),
            event_id=event_id,
            status="failed",
            prompt_version=TRANSLATE_VERSION,
            latency_ms=getattr(client, "last_latency_ms", 0),
            usage=getattr(client, "last_usage", {}),
            error=str(exc),
        )
        raise NewsAIError(f"Translation failed: {exc}") from exc

    title_en = str(result.get("title_en", "")).strip()
    summary_en = str(result.get("summary_en", "")).strip()
    detected = str(result.get("detected_language", language)).strip().lower()
    if not title_en:
        raise NewsAIError("Translation returned an empty title")
    translation = {
        "detected_language": detected or language,
        "title_en": title_en,
        "summary_en": summary_en,
        "model": getattr(client, "model_identifier", ""),
        "prompt_version": TRANSLATE_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "unchanged": False,
    }
    record_ai_call(
        database,
        provider=getattr(client, "provider_name", ""),
        model=getattr(client, "model_identifier", ""),
        event_id=event_id,
        status="ok",
        prompt_version=TRANSLATE_VERSION,
        latency_ms=getattr(client, "last_latency_ms", 0),
        usage=getattr(client, "last_usage", {}),
    )
    with database.session() as session:
        event = session.get(NewsEvent, event_id)
        if event is not None:
            event.translation_json = json.dumps(translation, default=str)
    return translation
