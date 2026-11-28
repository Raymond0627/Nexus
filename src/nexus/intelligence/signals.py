"""Cross-engine signal aggregation and portfolio risk gates (Phase 11).

The engine combines technical, model, news, and derivatives evidence into a
single ``-1..1`` score. It deliberately stays long-only: the paper account is a
spot simulator, so a bearish view means "avoid", never a short order.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.api import queries
from nexus.core.settings import Settings
from nexus.execution import paper as paper_engine
from nexus.storage.models import NewsEvent, NewsEventAsset, PaperOrder, Prediction
from nexus.storage.repositories import (
    latest_derivatives,
    latest_snapshots,
    load_candles,
)

logger = logging.getLogger(__name__)

WEIGHTS = {
    "technical": 0.40,
    "prediction": 0.30,
    "news": 0.20,
    "derivatives": 0.10,
}
NEWS_LOOKBACK_DAYS = 3
DAILY_STALE_MINUTES = 60


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _prediction_map(session: Session) -> dict[str, Prediction]:
    rows = session.scalars(select(Prediction).order_by(Prediction.predicted_at.desc())).all()
    latest: dict[str, Prediction] = {}
    for row in rows:
        latest.setdefault(row.asset.upper(), row)
    return latest


def _news_scores(session: Session) -> dict[str, float]:
    since = datetime.now(UTC) - timedelta(days=NEWS_LOOKBACK_DAYS)
    rows = session.execute(
        select(NewsEvent, NewsEventAsset)
        .join(NewsEventAsset, NewsEventAsset.event_id == NewsEvent.event_id)
        .where(NewsEvent.published_at >= since)
    ).all()
    totals: dict[str, float] = {}
    weights: dict[str, float] = {}
    for event, link in rows:
        direction = {"bullish": 1.0, "bearish": -1.0}.get(event.direction, 0.0)
        if direction == 0.0:
            continue
        weight = max(0.0, float(event.credibility)) * max(0.0, float(link.relevance))
        if weight <= 0:
            continue
        asset = link.asset.upper()
        totals[asset] = totals.get(asset, 0.0) + direction * weight
        weights[asset] = weights.get(asset, 0.0) + weight
    return {asset: _clamp(totals[asset] / weights[asset]) for asset in totals if weights.get(asset)}


def _derivatives_score(metric: Any) -> float:
    """Contrarian positioning score: crowded longs are a warning, not a buy."""
    funding = float(metric.funding_rate)
    ratio = float(metric.long_short_ratio)
    funding_component = _clamp(-funding / 0.0005)
    positioning_component = _clamp(-(ratio - 1.0) * 1.5)
    return _clamp((funding_component + positioning_component) / 2.0)


def _daily_returns(session: Session, symbol: str, limit: int = 120) -> pd.Series | None:
    frame = load_candles(session, symbol, "1d", limit=limit)
    if frame.empty:
        hourly = load_candles(session, symbol, "1h", limit=limit * 24)
        if hourly.empty:
            return None
        hourly = hourly.set_index("open_time")
        frame = hourly.resample("1D").last().dropna(subset=["close"]).reset_index()
    if len(frame) < 35:
        return None
    frame = frame.set_index("open_time").sort_index()
    return frame["close"].astype(float).pct_change().dropna().tail(limit)


def _max_correlation(
    session: Session,
    candidate: str,
    open_symbols: list[str],
) -> tuple[float, str | None]:
    if not open_symbols:
        return 0.0, None
    candidate_returns = _daily_returns(session, candidate)
    if candidate_returns is None:
        return 0.0, None
    highest = 0.0
    highest_symbol: str | None = None
    for symbol in open_symbols:
        other = _daily_returns(session, symbol)
        if other is None:
            continue
        joined = pd.concat(
            [candidate_returns.rename("candidate"), other.rename("other")],
            axis=1,
            join="inner",
        ).dropna()
        if len(joined) < 30:
            continue
        correlation = float(joined["candidate"].corr(joined["other"]))
        if math.isfinite(correlation) and correlation > highest:
            highest = correlation
            highest_symbol = symbol
    return highest, highest_symbol


def risk_checks(
    session: Session,
    settings: Settings,
) -> tuple[list[dict[str, str]], dict[str, Any], list[Any]]:
    state, positions = paper_engine.account_snapshot(session, settings)
    kill_file = settings.resolve_path(settings.trading.kill_switch_file)
    exposure_pct = state["exposure"] / state["equity"] * 100.0 if state["equity"] > 0 else 0.0
    daily_loss_pct = -float(state["daily_pnl_pct"])
    checks: list[dict[str, str]] = []

    if kill_file.exists():
        checks.append(
            {
                "key": "kill_switch",
                "label": "Kill switch",
                "status": "blocked",
                "detail": f"STOP_TRADING exists at {kill_file.name}",
            }
        )
    else:
        checks.append(
            {
                "key": "kill_switch",
                "label": "Kill switch",
                "status": "ok",
                "detail": "Inactive",
            }
        )

    loss_limit = settings.trading.daily_loss_limit_pct
    loss_detail = f"{daily_loss_pct:.2f}% used of {loss_limit:.2f}%"
    if daily_loss_pct >= loss_limit:
        checks.append(
            {
                "key": "daily_loss",
                "label": "Daily loss",
                "status": "blocked",
                "detail": loss_detail,
            }
        )
    elif daily_loss_pct >= loss_limit * 0.75:
        checks.append(
            {
                "key": "daily_loss",
                "label": "Daily loss",
                "status": "warn",
                "detail": loss_detail,
            }
        )
    else:
        checks.append(
            {
                "key": "daily_loss",
                "label": "Daily loss",
                "status": "ok",
                "detail": f"Day P&L {state['daily_pnl_pct']:+.2f}%",
            }
        )

    slots = settings.trading.max_open_positions - int(state["open_positions"])
    slots_detail = f"{int(state['open_positions'])} of {settings.trading.max_open_positions} used"
    checks.append(
        {
            "key": "position_slots",
            "label": "Position slots",
            "status": "blocked" if slots <= 0 else "ok",
            "detail": slots_detail,
        }
    )
    if exposure_pct >= settings.trading.max_total_exposure_pct:
        checks.append(
            {
                "key": "exposure",
                "label": "Total exposure",
                "status": "blocked",
                "detail": f"{exposure_pct:.1f}% of {settings.trading.max_total_exposure_pct:.1f}%",
            }
        )
    elif exposure_pct >= settings.trading.max_total_exposure_pct * 0.8:
        checks.append(
            {
                "key": "exposure",
                "label": "Total exposure",
                "status": "warn",
                "detail": f"{exposure_pct:.1f}% of {settings.trading.max_total_exposure_pct:.1f}%",
            }
        )
    else:
        checks.append(
            {
                "key": "exposure",
                "label": "Total exposure",
                "status": "ok",
                "detail": f"{exposure_pct:.1f}% of {settings.trading.max_total_exposure_pct:.1f}%",
            }
        )

    latest = latest_snapshots(session)
    observed_times = []
    for snapshot in latest.values():
        observed = snapshot.observed_at
        if observed is not None and observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        if observed is not None:
            observed_times.append(observed)
    newest = max(observed_times, default=None)
    freshness = "blocked"
    freshness_detail = "No market snapshots"
    if newest is not None:
        age_minutes = (datetime.now(UTC) - newest).total_seconds() / 60.0
        freshness = "ok" if age_minutes <= DAILY_STALE_MINUTES else "warn"
        freshness_detail = f"Newest ticker {age_minutes:.0f} min old"
    checks.append(
        {
            "key": "market_data",
            "label": "Market data",
            "status": freshness,
            "detail": freshness_detail,
        }
    )

    return checks, state, positions


def aggregate_signals(
    session: Session,
    settings: Settings,
    *,
    limit: int = 12,
) -> dict[str, Any]:
    rows = queries.market_rows(session, settings)
    macro = queries.macro_summary(session)
    predictions = _prediction_map(session)
    news = _news_scores(session)
    derivatives = latest_derivatives(session)
    checks, account, positions = risk_checks(session, settings)
    global_blockers = [
        f"{check['label']}: {check['detail']}" for check in checks if check["status"] == "blocked"
    ]
    open_symbols = [position.symbol for position in positions]
    pending = set(
        session.scalars(select(PaperOrder.symbol).where(PaperOrder.status == "pending")).all()
    )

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
        probability = float(prediction.probability) if prediction else None
        prediction_component = (
            _clamp((probability - 0.5) * 4.0) if probability is not None else None
        )
        news_component = news.get(asset)
        metric = derivatives.get(row["symbol"])
        derivatives_component = _derivatives_score(metric) if metric else None

        components = {
            "technical": technical,
            "prediction": prediction_component,
            "news": news_component,
            "derivatives": derivatives_component,
        }
        available = {key: value for key, value in components.items() if value is not None}
        weight_sum = sum(WEIGHTS[key] for key in available)
        composite = (
            sum(available[key] * WEIGHTS[key] for key in available) / weight_sum
            if weight_sum > 0
            else 0.0
        )

        minimum = settings.trading.min_signal_strength
        confirmed_long = (
            prediction is not None
            and prediction.side == "long"
            and probability is not None
            and probability >= prediction.threshold
            and composite >= minimum
        )
        if confirmed_long:
            side = "long"
        elif composite >= minimum * 1.5:
            side = "watch"
        elif composite <= -minimum:
            side = "avoid"
        else:
            side = "neutral"

        blockers: list[str] = list(global_blockers)
        if row["symbol"] in open_symbols:
            blockers.append("Position already open")
        if row["symbol"] in pending:
            blockers.append("Order already pending approval")
        if row.get("spread_bps") is not None and row["spread_bps"] > 25:
            blockers.append(f"Spread too wide ({row['spread_bps']:.1f} bps)")
        if row.get("liquidity_status") not in {"ok", None}:
            blockers.append(f"Liquidity status: {row.get('liquidity_status')}")
        if side == "long":
            correlation, correlated = _max_correlation(session, row["symbol"], open_symbols)
            if correlated is not None and correlation >= settings.trading.max_correlation:
                blockers.append(f"Correlation {correlation:.2f} with open {correlated}")

        atr_pct = _number(row.get("atr_pct"))
        stop_distance = _clamp(
            (atr_pct * 2.5) if atr_pct and atr_pct > 0 else 0.03,
            0.015,
            0.08,
        )
        equity = float(account["equity"])
        risk_budget = equity * settings.trading.risk_per_trade_pct / 100.0
        stake = min(
            risk_budget / stop_distance,
            equity * settings.trading.max_stake_pct / 100.0,
            float(account["cash"]),
        )
        stake = max(0.0, round(stake, 2))
        stop_price = round(price * (1.0 - stop_distance), 8)

        reasons = []
        if technical is not None:
            reasons.append(f"Technical score {technical:+.2f}")
        if probability is not None:
            reasons.append(f"Model long probability {probability:.1%}")
        if news_component is not None:
            reasons.append(f"News tone {news_component:+.2f}")
        if derivatives_component is not None:
            reasons.append(f"Positioning {derivatives_component:+.2f}")
        reasons.append(f"Macro {macro['regime']}")

        signals.append(
            {
                "symbol": row["symbol"],
                "base": asset,
                "price": price,
                "side": side,
                "composite": round(composite, 4),
                "conviction": round(abs(composite), 4),
                "technical_score": round(technical, 4) if technical is not None else None,
                "prediction_probability": round(probability, 4)
                if probability is not None
                else None,
                "news_score": round(news_component, 4) if news_component is not None else None,
                "derivatives_score": round(derivatives_component, 4)
                if derivatives_component is not None
                else None,
                "macro_regime": macro["regime"],
                "stake": stake,
                "stop_price": stop_price,
                "stop_distance_pct": round(stop_distance * 100.0, 2),
                "reasons": reasons,
                "blockers": blockers,
                "tradeable": side == "long" and not blockers and stake >= 10.0,
            }
        )

    order = {"long": 0, "watch": 1, "neutral": 2, "avoid": 3}
    signals.sort(key=lambda item: (order.get(item["side"], 9), -item["conviction"]))
    return {
        "as_of": queries.as_of(),
        "count": len(signals),
        "long_count": sum(1 for item in signals if item["side"] == "long"),
        "tradeable_count": sum(1 for item in signals if item["tradeable"]),
        "regime": macro["regime"],
        "checks": checks,
        "account": account,
        "rows": signals[:limit],
    }


def signal_for_symbol(
    session: Session,
    settings: Settings,
    symbol: str,
) -> dict[str, Any] | None:
    normalized = symbol.upper().strip()
    result = aggregate_signals(session, settings, limit=1000)
    for row in result["rows"]:
        if row["symbol"] == normalized:
            return row
    return None


def kill_switch_path(settings: Settings) -> str:
    return str(settings.resolve_path(settings.trading.kill_switch_file))


def set_kill_switch(settings: Settings, *, active: bool) -> dict[str, Any]:
    path = settings.resolve_path(settings.trading.kill_switch_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    if active:
        path.write_text(
            f"NEXUS paper trading halted at {datetime.now(UTC).isoformat()}\n",
            encoding="utf-8",
        )
    elif path.exists():
        path.unlink()
    return {"active": path.exists(), "path": str(path)}
