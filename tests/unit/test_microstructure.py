"""Tests for shared microstructure feature computation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from nexus.intelligence.microstructure import compute_microstructure


def _row(stamp: datetime, *, bid: float, ask: float, buy: float, sell: float) -> dict:
    return {
        "timestamp": stamp.isoformat(),
        "symbol": "BTC/USDT",
        "mark_price": (bid + ask) / 2,
        "index_price": (bid + ask) / 2,
        "bid": bid,
        "ask": ask,
        "depth_bid_5": 10_000.0,
        "depth_ask_5": 8_000.0,
        "depth_imbalance": (10_000.0 - 8_000.0) / 18_000.0,
        "buy_volume": buy,
        "sell_volume": sell,
        "trade_count": 1 if buy + sell > 0 else 0,
        "vwap": (bid + ask) / 2 if buy + sell > 0 else 0.0,
    }


def test_microstructure_features() -> None:
    now = datetime.now(UTC)
    rows = [
        _row(now - timedelta(seconds=offset), bid=60000.0, ask=60001.0, buy=1.0, sell=0.1)
        for offset in range(30, 0, -1)
    ]
    result = compute_microstructure(rows, now=now)
    assert result["samples"] == 30
    assert result["spread_bps"] > 0
    assert result["book_imbalance"] > 0
    assert result["trade_imbalance_5s"] > 0
    assert result["trade_intensity"] > 0
    assert result["last_trade_price"] > 0
    assert result["liquidity_ok"] is True
    assert -1.0 <= result["microstructure_score"] <= 1.0


def test_microstructure_does_not_use_future_rows() -> None:
    now = datetime.now(UTC)
    rows = [
        _row(now - timedelta(seconds=5), bid=60000.0, ask=60001.0, buy=1.0, sell=0.0),
        _row(now - timedelta(seconds=4), bid=60000.0, ask=60001.0, buy=1.0, sell=0.0),
        {
            **_row(now + timedelta(seconds=10), bid=70000.0, ask=70001.0, buy=100.0, sell=0.0),
            "depth_imbalance": 0.99,
        },
    ]
    result = compute_microstructure(rows, now=now)
    assert result["samples"] == 2
    assert result["best_bid"] == 60000.0
    assert result["trade_imbalance_5s"] == 1.0
