"""Paper execution, risk gates, signal aggregation, and daily-report tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import numpy as np
import pandas as pd
import pytest
import respx
from fastapi.testclient import TestClient

from nexus.api.app import create_app
from nexus.api.queries import engine_statuses
from nexus.core.settings import TradingConfig
from nexus.quant.backtest import event_study
from nexus.quant.dataset import triple_barrier_labels
from nexus.reporting.daily import render_daily_report
from nexus.storage.db import Database
from nexus.storage.models import NewsEvent, NewsEventAsset, Prediction
from nexus.storage.repositories import add_snapshots, replace_candles, upsert_assets


@pytest.fixture()
def trading_settings(test_settings, tmp_path):
    return test_settings.model_copy(
        update={
            "trading": TradingConfig(
                kill_switch_file=str(tmp_path / "STOP_TRADING"),
            )
        }
    )


@pytest.fixture()
def trading_app(trading_settings, sample_candles):
    app = create_app(trading_settings)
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
                },
                {
                    "symbol": "ETH/USDT",
                    "exchange_symbol": "ETHUSDT",
                    "base": "ETH",
                    "quote": "USDT",
                    "rank": 2,
                    "liquidity_status": "ok",
                },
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
                },
                {
                    "symbol": "ETH/USDT",
                    "bid": 49.9,
                    "ask": 50.1,
                    "spread_bps": 20.0,
                    "last_price": 50.0,
                    "quote_volume": 500_000_000.0,
                    "change_24h_pct": 1.5,
                    "observed_at": datetime.now(UTC),
                },
            ],
        )
    yield app
    app.state.database.dispose()


def test_paper_order_lifecycle(trading_app) -> None:
    with TestClient(trading_app) as client:
        created = client.post(
            "/api/paper/orders",
            json={"symbol": "BTC/USDT", "stake": 500, "stop_price": 90},
        )
        assert created.status_code == 200, created.text
        account = created.json()["account"]
        assert account["open_positions"] == 0
        assert account["orders"][0]["status"] == "pending"
        order_id = account["orders"][0]["id"]

        approved = client.post(f"/api/paper/orders/{order_id}/approve")
        assert approved.status_code == 200, approved.text
        account = approved.json()["account"]
        assert account["open_positions"] == 1
        assert account["positions"][0]["symbol"] == "BTC/USDT"
        assert account["fees_paid"] > 0
        position_id = account["positions"][0]["id"]

        closed = client.post(f"/api/paper/positions/{position_id}/close")
        assert closed.status_code == 200, closed.text
        account = closed.json()["account"]
        assert account["open_positions"] == 0
        assert account["realized_pnl"] < 0  # fees plus slippage
        assert account["equity"] < account["starting_balance"]


def test_reject_and_kill_switch(trading_app) -> None:
    with TestClient(trading_app) as client:
        created = client.post(
            "/api/paper/orders",
            json={"symbol": "BTC/USDT", "stake": 100},
        )
        assert created.status_code == 200
        order_id = created.json()["account"]["orders"][0]["id"]
        rejected = client.post(f"/api/paper/orders/{order_id}/reject")
        assert rejected.status_code == 200
        assert rejected.json()["account"]["orders"][0]["status"] == "rejected"

        active = client.post("/api/risk/kill-switch", json={"active": True})
        assert active.status_code == 200
        assert active.json()["active"] is True
        blocked = client.post(
            "/api/paper/orders",
            json={"symbol": "ETH/USDT", "stake": 100},
        )
        assert blocked.status_code == 400
        assert "Kill switch" in blocked.json()["detail"]

        cleared = client.post("/api/risk/kill-switch", json={"active": False})
        assert cleared.status_code == 200
        assert cleared.json()["active"] is False
        allowed = client.post(
            "/api/paper/orders",
            json={"symbol": "ETH/USDT", "stake": 100},
        )
        assert allowed.status_code == 200


def test_signal_aggregation_and_risk_api(trading_app) -> None:
    now = datetime.now(UTC)
    with trading_app.state.database.session() as session:
        session.add(
            Prediction(
                model_version="test-model",
                asset="BTC",
                timeframe="1h",
                horizon="8 candles",
                probability=0.62,
                side="long",
                threshold=0.55,
                feature_timestamp=now,
                predicted_at=now,
            )
        )
        session.add(
            NewsEvent(
                event_id="signal-news",
                source="test",
                source_tier="major",
                url="https://example.com/signal",
                canonical_url="https://example.com/signal",
                title="Bitcoin ETF demand accelerates",
                summary="Test event.",
                published_at=now,
                collected_at=now,
                text_hash="signal-hash",
                cluster_id="signal-news",
                category="etf",
                credibility=0.9,
                direction="bullish",
                impact_horizon="1d",
                confidence=0.8,
                is_high_impact=True,
                analysis_status="rules",
            )
        )
        session.add(NewsEventAsset(event_id="signal-news", asset="BTC", relevance=1.0))

    with TestClient(trading_app) as client:
        signals = client.get("/api/intelligence/signals")
        assert signals.status_code == 200, signals.text
        payload = signals.json()
        assert payload["count"] >= 1
        row = next(item for item in payload["rows"] if item["symbol"] == "BTC/USDT")
        assert row["prediction_probability"] == pytest.approx(0.62, abs=1e-6)
        assert row["news_score"] > 0
        assert row["stop_price"] < row["price"]
        assert row["stake"] > 0
        assert {check["key"] for check in payload["checks"]} >= {
            "kill_switch",
            "daily_loss",
            "position_slots",
            "exposure",
        }

        risk = client.get("/api/risk/status")
        assert risk.status_code == 200
        assert risk.json()["kill_switch_active"] is False
        assert risk.json()["limits"]["max_open_positions"] >= 1

        preview = client.get("/api/research/preview")
        assert preview.status_code == 200, preview.text
        assert "NEXUS Daily" in preview.json()["markdown"]
        assert "Risk gates" in preview.json()["markdown"]


def test_engine_statuses_reflect_runtime_state() -> None:
    rows = {
        row["key"]: row
        for row in engine_statuses(
            ai_configured=True,
            obsidian_configured=True,
            prediction_active=True,
            paper_active=True,
        )
    }
    assert rows["prediction"]["status"] == "active"
    assert rows["paper"]["status"] == "active"
    assert rows["risk"]["status"] == "active"
    assert rows["social"]["status"] == "deferred"
    assert rows["ai_router"]["status"] == "configured"
    assert rows["obsidian"]["status"] == "configured"


def test_triple_barrier_labels() -> None:
    frame = pd.DataFrame(
        {
            "open_time": pd.date_range("2026-01-01", periods=8, freq="h", tz="UTC"),
            "open": 100.0,
            "high": [100.2, 101.2, 100.2, 100.2, 100.2, 100.2, 100.2, 100.2],
            "low": [99.8, 99.8, 99.8, 99.8, 99.8, 99.8, 99.8, 99.8],
            "close": 100.0,
            "atr_pct": 0.0,
        }
    )
    labelled = triple_barrier_labels(frame, horizon=2, min_barrier=0.006)
    assert labelled["label"].iloc[0] == 1
    assert labelled["label"].isna().sum() == 2

    falling = frame.copy()
    falling.loc[1, "low"] = 99.0
    labelled_falling = triple_barrier_labels(falling, horizon=2, min_barrier=0.006)
    assert labelled_falling["label"].iloc[0] == 0


def test_event_study_is_cost_aware(test_settings) -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    rows = []
    for index in range(6):
        rows.append(
            {
                "asset": "BTC",
                "open_time": now + timedelta(hours=index * 8),
                "forward_return": 0.02 if index % 2 == 0 else -0.01,
                "label": 1 if index % 2 == 0 else 0,
            }
        )
    frame = pd.DataFrame(rows)
    probabilities = np.array([0.7, 0.7, 0.7, 0.4, 0.7, 0.7])
    result = event_study(frame, probabilities, test_settings, threshold=0.55)
    assert result["trade_count"] >= 1
    assert result["cost_pct"] == pytest.approx(0.3, abs=1e-9)
    assert result["equity_curve"][-1]["equity"] != 1.0


def test_daily_report_renders(trading_settings) -> None:
    database = Database(trading_settings.database_url)
    database.create_all()
    try:
        path, markdown = render_daily_report(trading_settings, database)
    finally:
        database.dispose()
    assert str(path).startswith("01-Daily")
    assert "# NEXUS Daily" in markdown
    assert "## Paper portfolio" in markdown
    assert "## Risk gates" in markdown
    assert "## Prediction model" in markdown


def test_futures_engine_long_short_and_leverage_cap(trading_app) -> None:
    from nexus.execution import futures_paper
    from nexus.execution.futures_paper import FuturesPaperError

    settings = trading_app.state.settings
    database = trading_app.state.database
    with database.session() as session:
        long_order = futures_paper.create_order(
            session,
            settings,
            None,
            symbol="BTC/USDT",
            side="long",
            margin=200,
            leverage=3,
            stop_price=90,
            take_profit_price=120,
        )
        long_position = futures_paper.approve_order(session, settings, None, long_order.id)
        assert long_position.side == "long"
        assert long_position.leverage == 3
        assert long_position.liquidation_price < long_position.entry_price
        account = futures_paper.account_state(session, settings, None)
        assert account["open_positions"] == 1
        assert account["margin_used"] == pytest.approx(200)
        closed = futures_paper.close_position(session, settings, None, long_position.id)
        assert closed.status == "closed"
        assert closed.realized_pnl != 0

        short_order = futures_paper.create_order(
            session,
            settings,
            None,
            symbol="ETH/USDT",
            side="short",
            margin=100,
            leverage=5,
            stop_price=55,
            take_profit_price=40,
        )
        short_position = futures_paper.approve_order(session, settings, None, short_order.id)
        assert short_position.side == "short"
        assert short_position.liquidation_price > short_position.entry_price

        with pytest.raises(FuturesPaperError):
            futures_paper.create_order(
                session,
                settings,
                None,
                symbol="BTC/USDT",
                side="long",
                margin=100,
                leverage=31,
            )


def test_futures_api_manual_and_auto_paper(trading_app) -> None:
    with TestClient(trading_app) as client:
        market = client.get("/api/futures/market")
        assert market.status_code == 200
        assert market.json()["count"] == 2

        signals = client.get("/api/futures/signals")
        assert signals.status_code == 200, signals.text
        assert signals.json()["count"] >= 1
        assert signals.json()["timeframe"] == "1m"

        created = client.post(
            "/api/futures/orders",
            json={
                "symbol": "BTC/USDT",
                "side": "long",
                "margin": 100,
                "leverage": 3,
                "stop_price": 90,
                "take_profit_price": 120,
            },
        )
        assert created.status_code == 200, created.text
        account = created.json()["account"]
        assert account["open_positions"] == 0
        order_id = next(order["id"] for order in account["orders"] if order["status"] == "pending")

        approved = client.post(f"/api/futures/orders/{order_id}/approve")
        assert approved.status_code == 200, approved.text
        account = approved.json()["account"]
        assert account["open_positions"] == 1
        position_id = account["positions"][0]["id"]

        closed = client.post(f"/api/futures/positions/{position_id}/close")
        assert closed.status_code == 200, closed.text
        assert closed.json()["account"]["open_positions"] == 0

        quick = client.post(
            "/api/futures/orders/quick",
            json={
                "symbol": "ETH/USDT",
                "side": "short",
                "margin": 50,
                "leverage": 5,
            },
        )
        assert quick.status_code == 200, quick.text
        assert quick.json()["account"]["open_positions"] == 1


@respx.mock
def test_futures_mark_feed() -> None:
    from nexus.adapters.derivatives.marks import FuturesMarkFeed

    respx.get("https://fapi.binance.com/fapi/v1/premiumIndex").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "symbol": "BTCUSDT",
                    "markPrice": "101.5",
                    "indexPrice": "101.4",
                    "lastFundingRate": "0.0001",
                    "nextFundingTime": 1795848000000,
                },
                {
                    "symbol": "NOPEUSDT",
                    "markPrice": "1.0",
                    "indexPrice": "1.0",
                    "lastFundingRate": "0",
                    "nextFundingTime": 1795848000000,
                },
            ],
        )
    )
    feed = FuturesMarkFeed(symbols=[], refresh_seconds=2)
    try:
        assert feed.refresh_once() == 2
        quote = feed.quote("BTC/USDT")
        assert quote is not None
        assert quote.mark_price == pytest.approx(101.5)
        assert quote.funding_rate == pytest.approx(0.0001)
    finally:
        feed.close()


def test_futures_requires_stop_at_high_leverage(trading_app) -> None:
    from nexus.execution import futures_paper
    from nexus.execution.futures_paper import FuturesPaperError

    settings = trading_app.state.settings
    with trading_app.state.database.session() as session:
        with pytest.raises(FuturesPaperError, match="stop price is required"):
            futures_paper.create_order(
                session,
                settings,
                None,
                symbol="BTC/USDT",
                side="long",
                margin=50,
                leverage=10,
            )
        with pytest.raises(FuturesPaperError, match="above the liquidation"):
            futures_paper.create_order(
                session,
                settings,
                None,
                symbol="BTC/USDT",
                side="long",
                margin=50,
                leverage=10,
                stop_price=80,
            )
