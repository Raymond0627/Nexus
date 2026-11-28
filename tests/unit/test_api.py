"""API contract tests with a seeded temporary database."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from nexus.api.app import create_app
from nexus.storage.models import NewsEvent, NewsEventAsset
from nexus.storage.repositories import add_snapshots, replace_candles, upsert_assets


@pytest.fixture()
def seeded_app(test_settings, sample_candles):
    app = create_app(test_settings)
    app.state.database.create_all()
    with app.state.database.session() as session:
        upsert_assets(
            session,
            [
                {
                    "symbol": "BTC/USDT",
                    "exchange_symbol": "BTCUSDT",
                    "base": "BTC",
                    "quote": "USDT",
                    "rank": 1,
                    "liquidity_status": "ok",
                }
            ],
        )
        replace_candles(session, "BTC/USDT", "1h", sample_candles)
        add_snapshots(
            session,
            [
                {
                    "symbol": "BTC/USDT",
                    "bid": 99.9,
                    "ask": 100.1,
                    "spread_bps": 20.0,
                    "last_price": 100.0,
                    "quote_volume": 1_000_000_000.0,
                    "change_24h_pct": 2.5,
                    "observed_at": datetime.now(UTC),
                }
            ],
        )
    yield app
    app.state.database.dispose()


def test_health_endpoint(seeded_app) -> None:
    with TestClient(seeded_app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["assets"] == 1
    assert payload["candles"] == 400
    assert payload["by_timeframe"]["1h"]["count"] == 400
    assert payload["engines"][0]["key"] == "technical"


def test_markets_and_overview(seeded_app) -> None:
    with TestClient(seeded_app) as client:
        markets = client.get("/api/markets").json()
        overview = client.get("/api/overview").json()

    assert markets["count"] == 1
    row = markets["rows"][0]
    assert row["symbol"] == "BTC/USDT"
    assert row["price"] is not None
    assert row["trend_regime"] in {"bull", "bear", "sideways", "unknown"}
    assert row["spread_bps"] == 20.0

    assert overview["account"]["paper_mode"] is True
    assert overview["account"]["open_positions"] == 0
    assert overview["regime"]["label"]
    assert overview["health"]["assets"] == 1


def test_candles_and_asset_detail(seeded_app) -> None:
    with TestClient(seeded_app) as client:
        detail = client.get("/api/assets/detail", params={"symbol": "BTC/USDT"})
        candles = client.get(
            "/api/assets/candles",
            params={"symbol": "BTC/USDT", "timeframe": "1h", "limit": 50},
        )

    assert detail.status_code == 200
    assert detail.json()["symbol"] == "BTC/USDT"
    assert detail.json()["summary"]["bars"] == 400

    assert candles.status_code == 200
    payload = candles.json()
    assert payload["count"] == 50
    assert payload["points"][-1]["close"] > 0
    assert "ema_20" in payload["points"][-1]


def test_invalid_requests(seeded_app) -> None:
    with TestClient(seeded_app) as client:
        bad_timeframe = client.get(
            "/api/assets/candles",
            params={"symbol": "BTC/USDT", "timeframe": "2m"},
        )
        unknown = client.get("/api/assets/detail", params={"symbol": "NOPE/USDT"})
        technical = client.get("/api/intelligence/technical")

    assert bad_timeframe.status_code == 400
    assert unknown.status_code == 404
    assert technical.status_code == 200
    assert technical.json()["engine"]["key"] == "technical"


def test_news_endpoints(seeded_app) -> None:
    now = datetime.now(UTC)
    with seeded_app.state.database.session() as session:
        session.add(
            NewsEvent(
                event_id="news-1",
                source="test",
                source_tier="major",
                url="https://example.com/news",
                canonical_url="https://example.com/news",
                title="Bitcoin ETF sees record inflows",
                summary="Crypto market news.",
                published_at=now,
                collected_at=now,
                text_hash="hash-1",
                cluster_id="news-1",
                category="etf",
                credibility=0.8,
                direction="bullish",
                impact_horizon="1w",
                confidence=0.7,
                is_high_impact=True,
                analysis_status="rules",
                analysis_json='{"key_facts": ["ETF inflow"]}',
            )
        )
        session.add(NewsEventAsset(event_id="news-1", asset="BTC", relevance=1.0))

    with TestClient(seeded_app) as client:
        listing = client.get("/api/news", params={"limit": 10})
        detail = client.get("/api/news/news-1")
        intelligence = client.get("/api/intelligence/news")
        overview = client.get("/api/overview")

    assert listing.status_code == 200
    assert listing.json()["rows"][0]["event_id"] == "news-1"
    assert detail.status_code == 200
    assert detail.json()["analysis"]["key_facts"] == ["ETF inflow"]
    assert intelligence.json()["total"] == 1
    assert overview.json()["news_count"] == 1
    assert overview.json()["latest_news"][0]["event_id"] == "news-1"
