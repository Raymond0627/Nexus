"""Long/short paper-futures signals from the fast watchlist scan."""

from __future__ import annotations

import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.api import queries
from nexus.core.settings import Settings
from nexus.execution.futures_paper import risk_checks
from nexus.intelligence.signals import (
    _derivatives_score,
    _news_scores,
    _prediction_map,
)
from nexus.storage.models import DirectionalModelRun, DirectionalPrediction

WEIGHTS = {
    "technical": 0.55,
    "prediction": 0.20,
    "news": 0.15,
    "derivatives": 0.10,
}


def _directional_map(session: Session) -> dict[str, dict[str, Any]]:
    run = session.scalars(
        select(DirectionalModelRun).order_by(DirectionalModelRun.created_at.desc()).limit(1)
    ).first()
    if run is None:
        return {}
    rows = session.scalars(
        select(DirectionalPrediction).where(
            DirectionalPrediction.model_version == run.model_version
        )
    ).all()
    return {
        row.asset.upper(): {
            "p_long": row.p_long,
            "p_short": row.p_short,
            "p_neutral": row.p_neutral,
            "direction": row.direction,
            "confidence": row.confidence,
        }
        for row in rows
    }


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def futures_signals(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    *,
    limit: int = 10,
) -> dict[str, Any]:
    rows = queries.futures_market_rows(session, settings)
    if feed is not None:
        quote_symbols = set(feed.quotes())
        if quote_symbols:
            rows = [row for row in rows if row["symbol"] in quote_symbols]
    macro = queries.macro_summary(session)
    directional = _directional_map(session)
    predictions = _prediction_map(session)
    news = _news_scores(session)
    derivatives = queries.latest_derivatives(session)
    checks, account, positions = risk_checks(session, settings, feed)
    blocked = [
        f"{check['label']}: {check['detail']}" for check in checks if check["status"] == "blocked"
    ]
    open_symbols = {position.symbol for position in positions}
    equity = float(account["equity"])
    available = float(account["available_margin"])
    min_strength = settings.futures.min_signal_strength
    leverage = settings.futures.default_leverage
    signals: list[dict[str, Any]] = []

    for row in rows:
        asset = str(row["base"]).upper()
        price = _number(row.get("price"))
        if price is None or price <= 0:
            continue
        technical = (
            _clamp(float(row["technical_score"]))
            if row.get("technical_score") is not None
            else None
        )
        prediction = predictions.get(asset)
        directional_row = directional.get(asset)
        if directional_row is not None:
            p_long = float(directional_row["p_long"])
            p_short = float(directional_row["p_short"])
            p_neutral = float(directional_row["p_neutral"])
            model_direction = str(directional_row["direction"])
            probability = p_long
            prediction_component = _clamp((p_long - p_short) * 2.0)
        else:
            probability = float(prediction.probability) if prediction else None
            p_long = probability
            p_short = None
            p_neutral = None
            model_direction = None
            prediction_component = (
                _clamp((probability - 0.5) * 4.0) if probability is not None else None
            )
        news_component = news.get(asset)
        metric = derivatives.get(row["symbol"])
        derivatives_component = _derivatives_score(metric) if metric is not None else None
        components = {
            "technical": technical,
            "prediction": prediction_component,
            "news": news_component,
            "derivatives": derivatives_component,
        }
        available_components = {
            key: value for key, value in components.items() if value is not None
        }
        weight_sum = sum(WEIGHTS[key] for key in available_components)
        composite = (
            sum(available_components[key] * WEIGHTS[key] for key in available_components)
            / weight_sum
            if weight_sum > 0
            else 0.0
        )

        if composite >= min_strength:
            side = "long"
        elif composite <= -min_strength:
            side = "short"
        else:
            side = "neutral"

        atr_pct = _number(row.get("atr_pct"))
        stop_distance = _clamp(
            (atr_pct * 2.5) if atr_pct and atr_pct > 0 else 0.012,
            0.008,
            0.05,
        )
        risk_budget = equity * settings.futures.risk_per_trade_pct / 100.0
        notional = risk_budget / stop_distance
        margin = min(
            notional / leverage,
            equity * settings.futures.max_margin_pct / 100.0,
            max(0.0, available),
        )
        margin = max(0.0, round(margin, 2))
        if side == "long":
            stop_price = price * (1.0 - stop_distance)
            take_profit = price * (1.0 + stop_distance * 1.5)
        else:
            stop_price = price * (1.0 + stop_distance)
            take_profit = price * (1.0 - stop_distance * 1.5)

        blockers = list(blocked)
        if row["symbol"] in open_symbols:
            blockers.append("Futures position already open")
        spread = _number(row.get("spread_bps"))
        if spread is not None and spread > settings.futures.max_spread_bps:
            blockers.append(f"Spread too wide ({spread:.1f} bps)")
        if row.get("timeframe") != settings.futures.timeframe:
            blockers.append(
                f"{settings.futures.timeframe} candles unavailable; using {row.get('timeframe')}"
            )
        if margin < 10:
            blockers.append("Suggested margin below $10")

        reasons = []
        if technical is not None:
            reasons.append(f"Technical {technical:+.2f}")
        if p_long is not None and p_short is not None:
            reasons.append(f"P(long) {p_long:.1%} · P(short) {p_short:.1%} · {model_direction}")
        elif probability is not None:
            reasons.append(f"Model P(long) {probability:.1%}")
        if news_component is not None:
            reasons.append(f"News {news_component:+.2f}")
        if derivatives_component is not None:
            reasons.append(f"Positioning {derivatives_component:+.2f}")
        reasons.append(f"Macro {macro['regime']}")

        signals.append(
            {
                "symbol": row["symbol"],
                "base": asset,
                "timeframe": row.get("timeframe", settings.futures.timeframe),
                "price": price,
                "side": side,
                "composite": round(composite, 4),
                "conviction": round(abs(composite), 4),
                "technical_score": round(technical, 4) if technical is not None else None,
                "prediction_probability": round(probability, 4)
                if probability is not None
                else None,
                "p_long": round(p_long, 4) if p_long is not None else None,
                "p_short": round(p_short, 4) if p_short is not None else None,
                "p_neutral": round(p_neutral, 4) if p_neutral is not None else None,
                "model_direction": model_direction,
                "news_score": round(news_component, 4) if news_component is not None else None,
                "derivatives_score": round(derivatives_component, 4)
                if derivatives_component is not None
                else None,
                "macro_regime": macro["regime"],
                "margin": margin,
                "leverage": leverage,
                "notional": round(margin * leverage, 2),
                "stop_price": round(stop_price, 8),
                "take_profit_price": round(take_profit, 8),
                "stop_distance_pct": round(stop_distance * 100.0, 2),
                "reasons": reasons,
                "blockers": blockers,
                "tradeable": side != "neutral" and not blockers and margin >= 10,
            }
        )

    order = {"long": 0, "short": 1, "neutral": 2}
    signals.sort(key=lambda item: (order.get(item["side"], 3), -item["conviction"]))
    return {
        "as_of": queries.as_of(),
        "timeframe": settings.futures.timeframe,
        "count": len(signals),
        "long_count": sum(1 for item in signals if item["side"] == "long"),
        "short_count": sum(1 for item in signals if item["side"] == "short"),
        "tradeable_count": sum(1 for item in signals if item["tradeable"]),
        "checks": checks,
        "account": account,
        "rows": signals[:limit],
    }
