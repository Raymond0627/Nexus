"""Dataset construction for the Phase 10 prediction baseline."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from nexus.core.settings import Settings
from nexus.intelligence.technical.features import compute_features
from nexus.storage.db import Database
from nexus.storage.repositories import get_assets, load_candles

logger = logging.getLogger(__name__)

FEATURE_COLUMNS = [
    "return_1",
    "return_3",
    "return_6",
    "return_12",
    "return_24",
    "log_return_1",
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
    "volume_zscore_20",
    "technical_score",
    "dist_ema20",
    "dist_ema50",
    "dist_ema200",
    "dist_vwap24",
    "hour_sin",
    "hour_cos",
    "dow_sin",
    "dow_cos",
    "trend_bull",
    "trend_bear",
    "vol_high",
    "vol_extreme",
]

HORIZON_CANDLES = 8
BARRIER_MIN = 0.006  # 0.6% > ~0.3% round-trip cost
BARRIER_ATR_MULTIPLE = 1.5


def triple_barrier_labels(
    frame: pd.DataFrame,
    *,
    horizon: int = HORIZON_CANDLES,
    min_barrier: float = BARRIER_MIN,
    atr_multiple: float = BARRIER_ATR_MULTIPLE,
) -> pd.DataFrame:
    """Add a conservative long-only triple-barrier label.

    Label 1 means the upper barrier was touched before the lower barrier.
    Label 0 means the lower barrier was touched first, or neither barrier was
    touched before time expiry. The lower barrier wins ties conservatively.
    """
    close = frame["close"].to_numpy(dtype="float64")
    high = frame["high"].to_numpy(dtype="float64")
    low = frame["low"].to_numpy(dtype="float64")
    atr_pct = (
        frame["atr_pct"].ffill().fillna(0.01).to_numpy(dtype="float64")
        if "atr_pct" in frame
        else np.full(len(frame), 0.01)
    )
    barrier = np.maximum(min_barrier, atr_multiple * atr_pct)
    labels = np.zeros(len(frame), dtype="float64")
    forward = np.full(len(frame), np.nan, dtype="float64")

    for index in range(max(0, len(frame) - horizon)):
        upper = close[index] * (1.0 + barrier[index])
        lower = close[index] * (1.0 - barrier[index])
        outcome = 0.0
        for step in range(index + 1, min(index + horizon + 1, len(frame))):
            if low[step] <= lower:
                outcome = 0.0
                break
            if high[step] >= upper:
                outcome = 1.0
                break
        labels[index] = outcome
        forward[index] = close[min(index + horizon, len(frame) - 1)] / close[index] - 1.0

    result = frame.copy()
    result["label"] = labels
    result["forward_return"] = forward
    result.loc[result.index[-horizon:], ["label", "forward_return"]] = np.nan
    return result


def _prepare_features(frame: pd.DataFrame) -> pd.DataFrame:
    enriched = compute_features(frame, "1h")
    close = enriched["close"]
    enriched["dist_ema20"] = close / enriched["ema_20"] - 1.0
    enriched["dist_ema50"] = close / enriched["ema_50"] - 1.0
    enriched["dist_ema200"] = close / enriched["ema_200"] - 1.0
    enriched["dist_vwap24"] = close / enriched["vwap_24"] - 1.0
    dates = pd.to_datetime(enriched["open_time"], utc=True)
    hour = dates.dt.hour + dates.dt.minute / 60.0
    enriched["hour_sin"] = np.sin(2.0 * np.pi * hour / 24.0)
    enriched["hour_cos"] = np.cos(2.0 * np.pi * hour / 24.0)
    dow = dates.dt.dayofweek.astype("float64")
    enriched["dow_sin"] = np.sin(2.0 * np.pi * dow / 7.0)
    enriched["dow_cos"] = np.cos(2.0 * np.pi * dow / 7.0)
    enriched["trend_bull"] = (enriched["trend_regime"] == "bull").astype("float64")
    enriched["trend_bear"] = (enriched["trend_regime"] == "bear").astype("float64")
    enriched["vol_high"] = enriched["volatility_regime"].isin(["high", "extreme"]).astype("float64")
    enriched["vol_extreme"] = (enriched["volatility_regime"] == "extreme").astype("float64")
    return enriched


def build_dataset(
    settings: Settings,
    database: Database,
    *,
    timeframe: str = "1h",
    horizon: int = HORIZON_CANDLES,
) -> pd.DataFrame:
    """Build a chronological cross-asset feature/label dataset."""
    frames: list[pd.DataFrame] = []
    with database.session() as session:
        assets = get_assets(session)
        for asset in assets:
            candles = load_candles(session, asset.symbol, timeframe)
            if len(candles) < 250:
                continue
            features = _prepare_features(candles)
            features = triple_barrier_labels(features, horizon=horizon)
            features["asset"] = asset.base.upper()
            features["symbol"] = asset.symbol
            frames.append(features)
    if not frames:
        raise RuntimeError("No candle history available for model training")

    data = pd.concat(frames, ignore_index=True)
    data = data.dropna(subset=[*FEATURE_COLUMNS, "label"])
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURE_COLUMNS)
    data = data.sort_values("open_time").reset_index(drop=True)
    data["label"] = data["label"].astype("int8")
    logger.info(
        "Dataset built: %d rows, %d assets, label rate %.3f",
        len(data),
        data["asset"].nunique(),
        float(data["label"].mean()),
    )
    return data


def dataset_version(data: pd.DataFrame, horizon: int) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return f"technical-{horizon}c-{stamp}-{len(data)}"


def directional_labels(
    frame: pd.DataFrame,
    *,
    horizon: int = 15,
    min_barrier: float = 0.003,
    atr_multiple: float = 1.5,
) -> pd.DataFrame:
    """Symmetric 3-class barriers: 0 short, 1 neutral, 2 long."""
    close = frame["close"].to_numpy(dtype="float64")
    high = frame["high"].to_numpy(dtype="float64")
    low = frame["low"].to_numpy(dtype="float64")
    atr_pct = (
        frame["atr_pct"].ffill().fillna(0.01).to_numpy(dtype="float64")
        if "atr_pct" in frame
        else np.full(len(frame), 0.01)
    )
    barrier = np.maximum(min_barrier, atr_multiple * atr_pct)
    labels = np.full(len(frame), np.nan, dtype="float64")
    forward = np.full(len(frame), np.nan, dtype="float64")

    for index in range(max(0, len(frame) - horizon)):
        upper = close[index] * (1.0 + barrier[index])
        lower = close[index] * (1.0 - barrier[index])
        outcome = 1.0
        for step in range(index + 1, min(index + horizon + 1, len(frame))):
            hit_long = high[step] >= upper
            hit_short = low[step] <= lower
            if hit_long and hit_short:
                outcome = 1.0
                break
            if hit_long:
                outcome = 2.0
                break
            if hit_short:
                outcome = 0.0
                break
        labels[index] = outcome
        forward[index] = close[min(index + horizon, len(frame) - 1)] / close[index] - 1.0

    result = frame.copy()
    result["direction_label"] = labels
    result["forward_return"] = forward
    return result


def build_directional_dataset(
    settings: Settings,
    database: Database,
    *,
    timeframe: str = "1m",
    horizon: int = 15,
    candle_limit: int = 20_000,
) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    with database.session() as session:
        assets = get_assets(session)
        for asset in assets:
            candles = load_candles(session, asset.symbol, timeframe, limit=candle_limit)
            if len(candles) < 300:
                continue
            features = _prepare_features(candles)
            features = directional_labels(features, horizon=horizon)
            features["asset"] = asset.base.upper()
            features["symbol"] = asset.symbol
            frames.append(features)
    if not frames:
        raise RuntimeError("No 1m candle history available for directional training")
    data = pd.concat(frames, ignore_index=True)
    data = data.dropna(subset=[*FEATURE_COLUMNS, "direction_label"])
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURE_COLUMNS)
    data = data.sort_values("open_time").reset_index(drop=True)
    data["direction_label"] = data["direction_label"].astype("int8")
    logger.info(
        "Directional dataset: %d rows, %d assets, class counts %s",
        len(data),
        data["asset"].nunique(),
        data["direction_label"].value_counts().to_dict(),
    )
    return data
