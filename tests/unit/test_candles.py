"""Candle validation, cleaning, and persistence tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from nexus.ingestion.candles import clean_candles, validate_candles
from nexus.storage.db import Database
from nexus.storage.repositories import load_candles, replace_candles


def test_clean_series_passes(sample_candles: pd.DataFrame) -> None:
    now = sample_candles["close_time"].iloc[-1].to_pydatetime()
    quality = validate_candles(sample_candles, "BTC/USDT", "1h", now=now)
    assert quality.rows == 400
    assert quality.duplicates == 0
    assert quality.gaps == 0
    assert quality.invalid_rows == 0
    assert quality.is_clean
    assert quality.is_fresh


def test_gaps_duplicates_and_invalid_rows_are_flagged(sample_candles: pd.DataFrame) -> None:
    frame = sample_candles.copy()
    frame = frame.drop(frame.index[10]).reset_index(drop=True)  # gap
    frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)  # duplicate
    frame.loc[5, "high"] = frame.loc[5, "low"] - 1.0  # invalid OHLC

    quality = validate_candles(frame, "BTC/USDT", "1h", now=datetime.now(UTC))
    assert quality.duplicates == 1
    assert quality.gaps == 1
    assert quality.invalid_rows == 1
    assert not quality.is_clean
    assert any("duplicate" in issue for issue in quality.issues)
    assert any("gap" in issue for issue in quality.issues)


def test_clean_candles_drops_invalid_and_duplicate_rows(sample_candles: pd.DataFrame) -> None:
    frame = sample_candles.copy()
    frame.loc[3, "high"] = frame.loc[3, "low"] - 1
    frame = pd.concat([frame, frame.iloc[[0]]], ignore_index=True)

    cleaned = clean_candles(frame)
    assert len(cleaned) == len(sample_candles) - 1
    assert cleaned["open_time"].is_monotonic_increasing
    assert not cleaned["open_time"].duplicated().any()


def test_sqlite_roundtrip(sample_candles: pd.DataFrame, tmp_path) -> None:
    database = Database(f"sqlite:///{(tmp_path / 'test.sqlite').as_posix()}")
    database.create_all()
    try:
        with database.session() as session:
            count = replace_candles(session, "BTC/USDT", "1h", sample_candles)
            loaded = load_candles(session, "BTC/USDT", "1h")
        assert count == 400
        assert len(loaded) == 400
        assert loaded["open_time"].is_monotonic_increasing
        assert loaded["close"].iloc[-1] == sample_candles["close"].iloc[-1]
    finally:
        database.dispose()
