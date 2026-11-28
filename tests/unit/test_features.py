"""Feature engineering, regimes, and multi-timeframe leakage tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd

from nexus.intelligence.technical.features import (
    compute_features,
    merge_higher_timeframes,
    summarize,
)


def test_features_are_causal(sample_candles: pd.DataFrame) -> None:
    prefix = compute_features(sample_candles.iloc[:300], "1h")
    full = compute_features(sample_candles, "1h").iloc[:300]

    numeric = [
        "sma_20",
        "ema_200",
        "rsi_14",
        "macd_hist",
        "atr_14",
        "adx_14",
        "technical_score",
        "return_24",
    ]
    for column in numeric:
        np.testing.assert_allclose(
            prefix[column].to_numpy(dtype=float),
            full[column].to_numpy(dtype=float),
            rtol=1e-9,
            atol=1e-9,
            equal_nan=True,
        )
    assert prefix["trend_regime"].tolist() == full["trend_regime"].tolist()


def test_regimes_and_summary(sample_candles: pd.DataFrame) -> None:
    features = compute_features(sample_candles, "1h")
    assert set(features["trend_regime"].unique()) <= {"bull", "bear", "sideways", "unknown"}
    assert set(features["volatility_regime"].unique()) <= {
        "low",
        "normal",
        "high",
        "extreme",
        "unknown",
    }
    summary = summarize(features)
    assert summary["bars"] == len(features)
    assert summary["trend_regime"] in {"bull", "bear", "sideways", "unknown"}
    assert summary["bias"] in {"long", "short", "neutral"}
    assert summary["technical_score"] is not None


def test_trend_classification_is_directional() -> None:
    times = pd.date_range("2026-01-01", periods=260, freq="1h", tz="UTC")
    rising = pd.DataFrame(
        {
            "open_time": times,
            "open": np.arange(1, 261),
            "high": np.arange(1, 261) + 1,
            "low": np.arange(1, 261) - 1,
            "close": np.arange(1, 261),
            "volume": 1000,
        }
    )
    falling = rising.assign(
        open=np.arange(260, 0, -1),
        high=np.arange(260, 0, -1) + 1,
        low=np.arange(260, 0, -1) - 1,
        close=np.arange(260, 0, -1),
    )
    assert compute_features(rising, "1h")["trend_regime"].iloc[-1] == "bull"
    assert compute_features(falling, "1h")["trend_regime"].iloc[-1] == "bear"


def test_higher_timeframe_merge_has_no_lookahead() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    base = pd.DataFrame(
        {
            "open_time": [start + timedelta(hours=i) for i in range(6)],
            "close": [100.0] * 6,
        }
    )
    higher = pd.DataFrame(
        {
            "open_time": [start, start + timedelta(hours=4)],
            "close_time": [start + timedelta(hours=4), start + timedelta(hours=8)],
            "rsi_14": [55.0, 60.0],
        }
    )

    merged = merge_higher_timeframes(base, {"4h": higher}, base_timeframe="1h")
    assert merged["rsi_14_4h"].iloc[0:4].isna().all()
    assert merged["rsi_14_4h"].iloc[4:6].tolist() == [55.0, 55.0]


def test_summary_empty_frame() -> None:
    result = summarize(pd.DataFrame())
    assert result["bars"] == 0
    assert result["price"] is None
    assert result["trend_regime"] == "unknown"
