"""Feature engineering, technical regimes, and multi-timeframe alignment."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from nexus.intelligence.technical.indicators import add_indicators

FEATURE_VERSION = "technical-v1"

NUMERIC_FEATURES = [
    "close",
    "return_1",
    "return_3",
    "return_6",
    "return_12",
    "return_24",
    "log_return_1",
    "ema_20",
    "ema_50",
    "ema_200",
    "rsi_14",
    "macd",
    "macd_signal",
    "macd_hist",
    "bb_width",
    "atr_pct",
    "adx_14",
    "plus_di_14",
    "minus_di_14",
    "obv_slope_10",
    "vwap_24",
    "volume_zscore_20",
]


def _clean_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def classify_trend(frame: pd.DataFrame) -> pd.Series:
    close = frame["close"]
    ema50 = frame["ema_50"]
    ema200 = frame["ema_200"]
    known = ema50.notna() & ema200.notna()
    bull = known & (close > ema200) & (ema50 > ema200)
    bear = known & (close < ema200) & (ema50 < ema200)
    sideways = known & ~bull & ~bear
    return pd.Series(
        np.select([bull, bear, sideways], ["bull", "bear", "sideways"], default="unknown"),
        index=frame.index,
        dtype="object",
    )


def classify_volatility(frame: pd.DataFrame, window: int = 200, min_periods: int = 50) -> pd.Series:
    percentile = frame["atr_pct"].rolling(window, min_periods=min_periods).rank(pct=True)
    labels = pd.Series("unknown", index=frame.index, dtype="object")
    labels[percentile < 0.25] = "low"
    labels[(percentile >= 0.25) & (percentile < 0.75)] = "normal"
    labels[(percentile >= 0.75) & (percentile < 0.90)] = "high"
    labels[percentile >= 0.90] = "extreme"
    return labels


def technical_score(frame: pd.DataFrame) -> pd.Series:
    trend = pd.Series(
        np.select(
            [
                (frame["close"] > frame["ema_200"]) & (frame["ema_50"] > frame["ema_200"]),
                (frame["close"] < frame["ema_200"]) & (frame["ema_50"] < frame["ema_200"]),
            ],
            [1.0, -1.0],
            default=0.0,
        ),
        index=frame.index,
    )
    rsi_component = ((frame["rsi_14"] - 50.0) / 50.0).clip(-1.0, 1.0)
    atr_safe = frame["atr_14"].replace(0.0, np.nan)
    macd_component = np.tanh(frame["macd_hist"] / atr_safe).fillna(0.0)
    adx_weight = (frame["adx_14"] / 50.0).clip(0.0, 1.0).fillna(0.0)
    score = 0.55 * trend + 0.25 * rsi_component.fillna(0.0) + 0.20 * macd_component * adx_weight
    score = score.clip(-1.0, 1.0)
    score = score.mask(frame["ema_200"].isna() | frame["rsi_14"].isna(), np.nan)
    return score


def compute_features(
    frame: pd.DataFrame,
    timeframe: str,
    *,
    feature_version: str = FEATURE_VERSION,
) -> pd.DataFrame:
    """Enrich an OHLCV frame with indicators, regimes, and a technical score."""
    if frame.empty:
        return frame.copy()
    out = add_indicators(frame)
    out["trend_regime"] = classify_trend(out)
    out["volatility_regime"] = classify_volatility(out)
    out["technical_score"] = technical_score(out)
    out["feature_version"] = feature_version
    out["timeframe"] = timeframe
    return out


def summarize(frame: pd.DataFrame) -> dict[str, Any]:
    """Latest-row summary used by the API and dashboard."""
    if frame.empty:
        return {
            "price": None,
            "change_24h_pct": None,
            "technical_score": None,
            "bias": "neutral",
            "trend_regime": "unknown",
            "volatility_regime": "unknown",
            "rsi_14": None,
            "macd_hist": None,
            "atr_pct": None,
            "adx_14": None,
            "volume_zscore_20": None,
            "last_candle": None,
            "bars": 0,
        }

    latest = frame.iloc[-1]
    close = _clean_float(latest.get("close"))
    change = None
    if len(frame) > 24 and close is not None:
        previous = _clean_float(frame["close"].iloc[-25])
        if previous:
            change = (close / previous - 1.0) * 100.0

    score = _clean_float(latest.get("technical_score"))
    if score is None:
        bias = "neutral"
    elif score > 0.25:
        bias = "long"
    elif score < -0.25:
        bias = "short"
    else:
        bias = "neutral"

    last_candle = latest.get("open_time")
    return {
        "price": close,
        "change_24h_pct": _clean_float(change),
        "technical_score": score,
        "bias": bias,
        "trend_regime": str(latest.get("trend_regime", "unknown")),
        "volatility_regime": str(latest.get("volatility_regime", "unknown")),
        "rsi_14": _clean_float(latest.get("rsi_14")),
        "macd_hist": _clean_float(latest.get("macd_hist")),
        "atr_pct": _clean_float(latest.get("atr_pct")),
        "adx_14": _clean_float(latest.get("adx_14")),
        "volume_zscore_20": _clean_float(latest.get("volume_zscore_20")),
        "last_candle": last_candle.isoformat()
        if hasattr(last_candle, "isoformat")
        else str(last_candle),
        "bars": int(len(frame)),
    }


def merge_higher_timeframes(
    base: pd.DataFrame,
    higher: Mapping[str, pd.DataFrame],
    *,
    base_timeframe: str = "1h",
) -> pd.DataFrame:
    """Merge higher-timeframe features without look-ahead.

    A higher-timeframe row is only joined when its ``close_time`` is at or
    before the base candle's ``open_time``. A 4h candle that closes at 04:00 is
    therefore invisible to the 1h candles at 01:00, 02:00, and 03:00.
    """
    if "open_time" not in base.columns:
        raise ValueError("base frame must contain open_time")
    merged = base.sort_values("open_time").reset_index(drop=True)

    for timeframe, frame in higher.items():
        if timeframe == base_timeframe or frame.empty:
            continue
        if "close_time" not in frame.columns:
            raise ValueError(f"higher timeframe {timeframe} must contain close_time")
        subset = frame.copy()
        feature_columns = [
            column
            for column in subset.columns
            if column not in {"open_time", "close_time", "feature_version", "timeframe"}
        ]
        rename = {column: f"{column}_{timeframe}" for column in feature_columns}
        subset = subset[["close_time", *feature_columns]].rename(
            columns={**rename, "close_time": f"close_time_{timeframe}"}
        )
        subset = subset.sort_values(f"close_time_{timeframe}").drop_duplicates(
            f"close_time_{timeframe}"
        )
        merged = pd.merge_asof(
            merged.sort_values("open_time"),
            subset,
            left_on="open_time",
            right_on=f"close_time_{timeframe}",
            direction="backward",
        )
        merged = merged.drop(columns=[f"close_time_{timeframe}"])
    return merged.reset_index(drop=True)
