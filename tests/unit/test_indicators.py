"""Indicator correctness and causality tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from nexus.intelligence.technical.indicators import (
    add_indicators,
    adx,
    atr,
    bollinger,
    ema,
    macd,
    obv,
    rsi,
    sma,
)


def test_sma_and_ema_known_values() -> None:
    close = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0])
    assert sma(close, 3).tolist()[2:] == [2.0, 3.0, 4.0]
    assert sma(close, 3).iloc[:2].isna().all()

    ema_values = ema(close, 3)
    assert ema_values.iloc[2] == pytest.approx(2.25)
    assert ema_values.iloc[3] == pytest.approx(3.125)


def test_rsi_extremes() -> None:
    rising = pd.Series(np.arange(1.0, 40.0))
    falling = pd.Series(np.arange(40.0, 1.0, -1.0))
    flat = pd.Series([5.0] * 40)

    assert rsi(rising, 14).iloc[-1] == pytest.approx(100.0)
    assert rsi(falling, 14).iloc[-1] == pytest.approx(0.0)
    assert rsi(flat, 14).iloc[-1] == pytest.approx(50.0)


def test_macd_bollinger_atr_adx_shapes(sample_candles: pd.DataFrame) -> None:
    macd_frame = macd(sample_candles["close"])
    assert list(macd_frame.columns) == ["macd", "macd_signal", "macd_hist"]
    assert macd_frame["macd_hist"].notna().sum() > 0

    bb = bollinger(sample_candles["close"]).dropna()
    assert (bb["bb_upper"] >= bb["bb_mid"]).all()
    assert (bb["bb_mid"] >= bb["bb_lower"]).all()

    atr_values = atr(sample_candles["high"], sample_candles["low"], sample_candles["close"])
    assert atr_values.dropna().gt(0).all()

    adx_frame = adx(sample_candles["high"], sample_candles["low"], sample_candles["close"])
    assert list(adx_frame.columns) == ["plus_di_14", "minus_di_14", "adx_14"]
    assert adx_frame["adx_14"].dropna().between(0, 100).all()


def test_obv_direction(sample_candles: pd.DataFrame) -> None:
    values = obv(sample_candles["close"], sample_candles["volume"])
    assert len(values) == len(sample_candles)
    assert values.notna().all()


def test_add_indicators_columns(sample_candles: pd.DataFrame) -> None:
    enriched = add_indicators(sample_candles)
    expected = {
        "sma_20",
        "ema_200",
        "rsi_14",
        "macd",
        "macd_signal",
        "macd_hist",
        "bb_upper",
        "bb_width",
        "atr_14",
        "atr_pct",
        "adx_14",
        "obv",
        "vwap_24",
        "volume_zscore_20",
        "return_1",
        "return_24",
        "log_return_1",
    }
    assert expected <= set(enriched.columns)
    assert len(enriched) == len(sample_candles)


def test_indicators_are_causal(sample_candles: pd.DataFrame) -> None:
    prefix = add_indicators(sample_candles.iloc[:250]).iloc[-1]
    full = add_indicators(sample_candles).iloc[249]
    columns = [
        "sma_20",
        "ema_20",
        "ema_200",
        "rsi_14",
        "macd_hist",
        "atr_14",
        "adx_14",
        "obv",
        "vwap_24",
        "return_24",
    ]
    for column in columns:
        assert prefix[column] == pytest.approx(full[column], rel=1e-9, abs=1e-9)
