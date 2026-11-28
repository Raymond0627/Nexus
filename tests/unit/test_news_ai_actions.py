"""On-demand news AI analysis and translation tests (mocked provider)."""

from __future__ import annotations

from datetime import UTC, datetime

from nexus.ai import news_actions
from nexus.ai.news_actions import (
    analyze_event,
    detect_language,
    translate_event,
)
from nexus.storage.db import Database
from nexus.storage.models import AICallLog, NewsEvent


class FakeClient:
    provider_name = "OpenCode Go"
    model_identifier = "deepseek-v4.1-flash"
    last_latency_ms = 12
    last_usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}

    def __init__(self, translation: bool = False) -> None:
        self.translation = translation

    def chat_json(self, **_: object) -> dict:
        if self.translation:
            return {
                "detected_language": "zh",
                "title_en": "Japanese game company plans to sell 5,932 SOL",
                "summary_en": (
                    "The company announced a plan to sell SOL and withdraw from an SBI crypto fund."
                ),
            }
        return {
            "category": "general",
            "affected_assets": ["SOL"],
            "direction": "neutral",
            "impact_horizon": "1d",
            "confidence": 0.6,
            "key_facts": ["Company plans to sell 5,932 SOL"],
            "interpretation": "The sale is a treasury action, not a market-wide signal.",
            "uncertainties": ["Execution timing is unknown"],
            "source_quality": "single-source",
            "prompt_version": "news-v1",
        }


def _event() -> NewsEvent:
    now = datetime.now(UTC)
    return NewsEvent(
        event_id="translate-1",
        source="cryptocurrency.cv",
        source_tier="aggregator",
        url="https://example.com/news",
        canonical_url="https://example.com/news",
        title="日本游戏公司拟清仓约 5932 枚 SOL，并申请退出 SBI 加密基金",
        summary="该公司计划出售 SOL，并撤回对 SBI Crypto Fund 的出资。",
        published_at=now,
        collected_at=now,
        text_hash="translate-hash",
        cluster_id="translate-1",
        category="general",
        credibility=0.55,
        direction="neutral",
        impact_horizon="1d",
        confidence=0.5,
        is_high_impact=False,
        analysis_status="rules",
    )


def _settings(test_settings):
    return test_settings.model_copy(
        update={"ai": test_settings.ai.model_copy(update={"enabled": True})}
    )


def test_detect_language() -> None:
    assert detect_language("日本游戏公司拟清仓约 5932 枚 SOL") == "zh"
    assert detect_language("Bitcoin ETF sees record inflows") == "en"
    assert detect_language("Биткоин обновил максимум") == "ru"


def test_translate_event_persists_and_logs(test_settings, monkeypatch) -> None:
    database = Database(test_settings.database_url)
    database.create_all()
    settings = _settings(test_settings)
    event = _event()
    fake = FakeClient(translation=True)
    monkeypatch.setattr(news_actions, "build_ai_client", lambda _settings: fake)
    try:
        with database.session() as session:
            session.add(event)
        with database.session() as session:
            stored = session.get(NewsEvent, event.event_id)
            assert stored is not None
            result = translate_event(settings, database, event.event_id)
        assert result["title_en"].startswith("Japanese game company")
        with database.session() as session:
            stored = session.get(NewsEvent, event.event_id)
            assert stored is not None
            assert stored.translation_json is not None
            assert session.query(AICallLog).count() == 1
    finally:
        database.dispose()


def test_analyze_event_updates_ai_fields(test_settings, monkeypatch) -> None:
    database = Database(test_settings.database_url)
    database.create_all()
    settings = _settings(test_settings)
    event = _event()
    fake = FakeClient(translation=False)
    monkeypatch.setattr("nexus.ai.router.build_ai_client", lambda _settings: fake)
    try:
        with database.session() as session:
            session.add(event)
        with database.session() as session:
            stored = session.get(NewsEvent, event.event_id)
            assert stored is not None
            result = analyze_event(settings, database, event.event_id, ["SOL"])
        assert result["direction"] == "neutral"
        with database.session() as session:
            stored = session.get(NewsEvent, event.event_id)
            assert stored is not None
            assert stored.analysis_status == "ai"
            assert stored.model == "deepseek-v4.1-flash"
            assert stored.analysis_json is not None
            assert session.query(AICallLog).count() == 1
    finally:
        database.dispose()
