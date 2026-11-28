"""Technical indicators implemented with pandas/NumPy.

Every calculation is causal (rolling/ewm only). There are no future shifts in
this module; target construction belongs to the prediction phase.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI with explicit handling of flat/one-sided windows."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    result = 100.0 - 100.0 / (1.0 + rs)
    result = result.mask((avg_gain == 0) & (avg_loss == 0), 50.0)
    result = result.mask((avg_loss == 0) & (avg_gain > 0), 100.0)
    result = result.mask((avg_gain == 0) & (avg_loss > 0), 0.0)
    return result


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    fast_ema = ema(close, fast)
    slow_ema = ema(close, slow)
    line = fast_ema - slow_ema
    signal_line = ema(line, signal)
    return pd.DataFrame({"macd": line, "macd_signal": signal_line, "macd_hist": line - signal_line})


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    previous_close = close.shift(1)
    ranges = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    )
    return ranges.max(axis=1)


def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    return (
        true_range(high, low, close)
        .ewm(alpha=1.0 / period, adjust=False, min_periods=period)
        .mean()
    )


def bollinger(close: pd.Series, period: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    mid = sma(close, period)
    std = close.rolling(period, min_periods=period).std(ddof=0)
    upper = mid + num_std * std
    lower = mid - num_std * std
    width = (upper - lower) / mid.replace(0.0, np.nan)
    return pd.DataFrame({"bb_upper": upper, "bb_mid": mid, "bb_lower": lower, "bb_width": width})


def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.DataFrame:
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=high.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=high.index,
    )
    atr_values = atr(high, low, close, period)
    plus_smooth = plus_dm.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    minus_smooth = minus_dm.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_di = 100.0 * plus_smooth / atr_values.replace(0.0, np.nan)
    minus_di = 100.0 * minus_smooth / atr_values.replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
    adx_values = dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    return pd.DataFrame({"plus_di_14": plus_di, "minus_di_14": minus_di, "adx_14": adx_values})


def obv(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff()).fillna(0.0)
    return (direction * volume.fillna(0.0)).cumsum()


def rolling_vwap(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    volume: pd.Series,
    period: int = 24,
) -> pd.Series:
    typical = (high + low + close) / 3.0
    numerator = (typical * volume).rolling(period, min_periods=period).sum()
    denominator = volume.rolling(period, min_periods=period).sum()
    return numerator / denominator.replace(0.0, np.nan)


def volume_zscore(volume: pd.Series, period: int = 20) -> pd.Series:
    mean = volume.rolling(period, min_periods=period).mean()
    std = volume.rolling(period, min_periods=period).std(ddof=0)
    return (volume - mean) / std.replace(0.0, np.nan)


def add_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of OHLCV data with the standard technical columns."""
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"OHLCV frame missing columns: {sorted(missing)}")

    out = frame.copy()
    close = out["close"]
    high = out["high"]
    low = out["low"]
    volume = out["volume"]

    for period in (20, 50, 200):
        out[f"sma_{period}"] = sma(close, period)
        out[f"ema_{period}"] = ema(close, period)

    out["rsi_14"] = rsi(close, 14)
    macd_frame = macd(close)
    out = out.join(macd_frame)
    out = out.join(bollinger(close))
    out["atr_14"] = atr(high, low, close, 14)
    out["atr_pct"] = out["atr_14"] / close.replace(0.0, np.nan)
    out = out.join(adx(high, low, close, 14))
    out["obv"] = obv(close, volume)
    out["obv_slope_10"] = out["obv"].diff(10)
    out["vwap_24"] = rolling_vwap(high, low, close, volume, 24)
    out["volume_zscore_20"] = volume_zscore(volume, 20)

    for period in (1, 3, 6, 12, 24):
        out[f"return_{period}"] = close.pct_change(period)
    out["log_return_1"] = np.log(close.replace(0.0, np.nan)).diff()
    return out
