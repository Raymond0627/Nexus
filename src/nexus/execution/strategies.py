"""Shared scoring rules for the three paper bot models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class StrategyParams:
    entry_threshold: float
    min_technical_long: float
    min_technical_short: float
    tp_multiple: float
    time_stop_minutes: int
    stop_atr_multiple: float = 8.0
    min_stop_pct: float = 0.02
    max_stop_pct: float = 0.03
    min_probability_long: float = 0.0
    min_probability_short: float = 0.0
    trend_filter: bool = False
    probability_alignment: bool = False
    allow_short: bool = True


STRATEGIES: dict[str, StrategyParams] = {
    "momentum": StrategyParams(
        entry_threshold=0.20,
        min_technical_long=0.80,
        min_technical_short=0.95,
        tp_multiple=1.0,
        time_stop_minutes=30,
        trend_filter=True,
        allow_short=False,
    ),
    "sentiment": StrategyParams(
        entry_threshold=0.30,
        min_technical_long=0.70,
        min_technical_short=0.95,
        tp_multiple=1.0,
        time_stop_minutes=30,
        trend_filter=False,
        allow_short=False,
    ),
    "ensemble": StrategyParams(
        entry_threshold=0.18,
        min_technical_long=0.70,
        min_technical_short=0.70,
        tp_multiple=1.0,
        time_stop_minutes=30,
        min_probability_long=0.50,
        min_probability_short=0.45,
        trend_filter=False,
        probability_alignment=True,
        allow_short=True,
    ),
}

STRATEGY_ALIASES = {
    "rule_momentum": "momentum",
    "event_sentiment": "sentiment",
    "ensemble_ml": "ensemble",
}

BOT_TIMEFRAMES = ("1s", "1m", "5m", "15m", "30m", "1h")
TIMEFRAME_HOLD_MINUTES = {
    "1m": 30,
    "5m": 60,
    "15m": 120,
    "30m": 240,
    "1h": 480,
}
TICK_STOP_PCT = 0.0015
TICK_HOLD_SECONDS = 30
TICK_MAX_POSITIONS = 3


def normalize_strategy_key(key: str) -> str:
    return STRATEGY_ALIASES.get(key, key)


def evaluate_strategy(
    key: str,
    *,
    technical: float,
    derivative: float = 0.0,
    news: float = 0.0,
    ai_news: float = 0.0,
    macro: float = 0.0,
    breadth: float = 0.0,
    p_long: float = 0.0,
    p_short: float = 0.0,
    trend_regime: str = "unknown",
) -> dict[str, Any] | None:
    params = STRATEGIES[normalize_strategy_key(key)]
    sign = 1.0 if technical > 0 else -1.0
    if sign > 0 and technical < params.min_technical_long:
        return None
    if sign < 0 and abs(technical) < params.min_technical_short:
        return None
    if sign < 0 and not params.allow_short:
        return None
    if params.trend_filter:
        if sign > 0 and trend_regime == "bear":
            return None
        if sign < 0 and trend_regime == "bull":
            return None

    if key == "momentum":
        score = 0.58 * technical + 0.22 * derivative + 0.20 * breadth
    elif key == "sentiment":
        score = 0.34 * technical + 0.28 * news + 0.20 * ai_news + 0.10 * derivative + 0.08 * macro
    else:
        if sign > 0 and p_long < params.min_probability_long:
            return None
        if sign < 0 and p_short < params.min_probability_short:
            return None
        if params.probability_alignment:
            if sign > 0 and p_long < p_short:
                return None
            if sign < 0 and p_short < p_long:
                return None
        prediction = p_long - p_short
        score = (
            0.42 * prediction
            + 0.25 * technical
            + 0.10 * news
            + 0.10 * ai_news
            + 0.08 * derivative
            + 0.05 * breadth
        )
    score = max(-1.0, min(1.0, score))
    if score >= params.entry_threshold:
        side = "long"
    elif score <= -params.entry_threshold:
        side = "short"
    else:
        return None
    if side == "short" and not params.allow_short:
        return None
    return {
        "side": side,
        "score": score,
        "confidence": abs(score),
    }
