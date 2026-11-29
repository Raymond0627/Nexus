"""Tests for the streaming ingest snapshot and recorder."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pandas as pd

from nexus.streaming.recorder import COLUMNS, StreamRecorder
from nexus.streaming.service import StreamingService, percentile


def _streaming_settings(test_settings):
    settings = test_settings.model_copy(deep=True)
    settings.streaming = settings.streaming.model_copy(
        update={
            "enabled": True,
            "recorder_enabled": False,
            "symbols": ["BTC/USDT"],
            "streams": ["markPrice@1s", "bookTicker", "aggTrade", "depth5@100ms"],
        }
    )
    return settings


def test_snapshot_aggregates_mark_book_trades_and_depth(test_settings) -> None:
    settings = _streaming_settings(test_settings)
    service = StreamingService(settings, feed=None)
    now = datetime.now(UTC)
    event_ms = int((now - timedelta(milliseconds=80)).timestamp() * 1000)
    messages = [
        {
            "stream": "btcusdt@markPrice@1s",
            "data": {
                "e": "markPriceUpdate",
                "E": event_ms,
                "s": "BTCUSDT",
                "p": "60000.0",
                "i": "59999.0",
                "r": "0.0001",
                "T": event_ms + 3600_000,
            },
        },
        {
            "stream": "btcusdt@bookTicker",
            "data": {"s": "BTCUSDT", "b": "59990.0", "B": "2.0", "a": "60010.0", "A": "1.0"},
        },
        {
            "stream": "btcusdt@aggTrade",
            "data": {"s": "BTCUSDT", "p": "60000.0", "q": "0.5", "m": False, "T": event_ms},
        },
        {
            "stream": "btcusdt@aggTrade",
            "data": {"s": "BTCUSDT", "p": "60001.0", "q": "0.25", "m": True, "T": event_ms},
        },
        {
            "stream": "btcusdt@depth5@100ms",
            "data": {
                "s": "BTCUSDT",
                "b": [["59990.0", "2.0"], ["59980.0", "1.0"]],
                "a": [["60010.0", "1.0"], ["60020.0", "0.5"]],
            },
        },
    ]
    for message in messages:
        service._handle_raw(json.dumps(message))

    rows = service.snapshot_rows(now=now)
    assert len(rows) == 1
    row = rows[0]
    assert row["symbol"] == "BTC/USDT"
    assert row["mark_price"] == 60000.0
    assert row["bid"] == 59990.0
    assert row["ask"] == 60010.0
    assert row["buy_volume"] == 0.5
    assert row["sell_volume"] == 0.25
    assert row["trade_count"] == 2
    assert row["depth_imbalance"] > 0
    assert row["latency_ms"] is not None and row["latency_ms"] >= 0

    stale_rows = service.snapshot_rows(now=now + timedelta(seconds=10))
    assert stale_rows[0]["stale"] is True
    status = service.status()
    assert status["messages"] >= len(messages)
    assert status["latency_ms"]["samples"] >= 1


def test_recorder_writes_readable_parquet(test_settings, tmp_path) -> None:
    settings = test_settings.model_copy(deep=True)
    settings.streaming = settings.streaming.model_copy(
        update={
            "recorder_enabled": True,
            "recorder_dir": str(tmp_path / "streams"),
            "flush_seconds": 5,
        }
    )
    recorder = StreamRecorder(settings)
    stamp = datetime.now(UTC).isoformat()
    recorder.push(
        {
            "timestamp": stamp,
            "symbol": "BTC/USDT",
            "mark_price": 60000.0,
            "index_price": 59999.0,
            "funding_rate": 0.0001,
            "bid": 59990.0,
            "ask": 60010.0,
            "bid_qty": 2.0,
            "ask_qty": 1.0,
            "spread_bps": 3.33,
            "depth_bid_5": 100000.0,
            "depth_ask_5": 50000.0,
            "depth_imbalance": 0.33,
            "buy_volume": 4.0,
            "sell_volume": 2.0,
            "trade_count": 3,
            "vwap": 60000.0,
            "latency_ms": 80.0,
            "stale": False,
        }
    )
    recorder.maybe_flush(force=True)
    files = list((tmp_path / "streams").rglob("*.parquet"))
    assert files
    frame = pd.read_parquet(files[0])
    assert list(frame.columns) == COLUMNS
    assert frame.iloc[0]["symbol"] == "BTC/USDT"
    assert frame.iloc[0]["mark_price"] == 60000.0
    assert recorder.stats()["rows"] == 1
    recorder.close()


def test_percentile() -> None:
    assert percentile([], 0.5) is None
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.5) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0, 5.0], 0.95) == 5.0
