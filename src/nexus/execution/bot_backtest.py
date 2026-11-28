"""Out-of-sample bot comparison on the directional model's chronological holdout."""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import select

from nexus.core.settings import Settings
from nexus.execution.strategies import STRATEGIES, evaluate_strategy
from nexus.storage.db import Database
from nexus.storage.models import (
    DerivativesMetric,
    DirectionalModelRun,
    MacroObservation,
    NewsEvent,
    NewsEventAsset,
)

logger = logging.getLogger(__name__)

WINDOW = timedelta(days=3)
WINDOW_NS = int(WINDOW.total_seconds() * 1_000_000_000)
BOT_KEYS = ("momentum", "sentiment", "ensemble")
BOT_NAMES = {
    "momentum": "Momentum Rules",
    "sentiment": "Event & Sentiment",
    "ensemble": "Ensemble ML",
}
BOT_COLORS = {"momentum": "#fcd535", "sentiment": "#3b82f6", "ensemble": "#0ecb81"}


def _utc(value: pd.Timestamp) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _finite(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _nearest_holdout(database: Database, model_version: str | None) -> dict[str, Any]:
    with database.session() as session:
        query = select(DirectionalModelRun)
        if model_version:
            query = query.where(DirectionalModelRun.model_version == model_version)
        run = session.scalars(
            query.order_by(DirectionalModelRun.created_at.desc()).limit(1)
        ).first()
        if run is None:
            raise RuntimeError("No directional model run found; run `train-directional` first")
        metrics = json.loads(run.metrics_json or "{}")
        path = metrics.get("holdout_path")
        if not path:
            raise RuntimeError(
                "The selected model has no holdout file; retrain with `train-directional`"
            )
        return {
            "model_version": run.model_version,
            "holdout_path": path,
            "metrics": metrics,
            "horizon": run.horizon_candles,
            "barrier": run.barrier_pct,
        }


def _load_holdout(path: str) -> pd.DataFrame:
    frame = pd.read_parquet(path)
    frame["open_time"] = pd.to_datetime(frame["open_time"], utc=True)
    frame = frame.dropna(
        subset=["open_time", "symbol", "close", "technical_score", "p_long", "p_short"]
    )
    frame = frame.sort_values(["open_time", "symbol"]).reset_index(drop=True)
    if frame.empty:
        raise RuntimeError("The directional holdout is empty")
    return frame


def _news_events(
    database: Database,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> tuple[
    dict[str, list[tuple[pd.Timestamp, float, float]]],
    dict[str, list[tuple[pd.Timestamp, float, float]]],
]:
    rules: dict[str, list[tuple[pd.Timestamp, float, float]]] = {}
    ai: dict[str, list[tuple[pd.Timestamp, float, float]]] = {}
    with database.session() as session:
        rows = session.execute(
            select(NewsEvent, NewsEventAsset)
            .join(NewsEventAsset, NewsEventAsset.event_id == NewsEvent.event_id)
            .where(
                NewsEvent.published_at >= (start - WINDOW).to_pydatetime(),
                NewsEvent.published_at <= end.to_pydatetime(),
            )
        ).all()
    for event, link in rows:
        published = _utc(event.published_at)
        asset = str(link.asset).upper()
        credibility = max(0.0, _finite(event.credibility))
        relevance = max(0.0, _finite(link.relevance))
        direction = {"bullish": 1.0, "bearish": -1.0}.get(str(event.direction).lower(), 0.0)
        if direction and credibility > 0 and relevance > 0:
            rules.setdefault(asset, []).append(
                (published, direction * credibility * relevance, credibility * relevance)
            )
        if str(event.analysis_status).lower() != "ai":
            continue
        try:
            analysis = json.loads(event.analysis_json or "{}")
        except (TypeError, ValueError):
            continue
        ai_direction = {"bullish": 1.0, "bearish": -1.0}.get(
            str(analysis.get("direction", "")).lower(), 0.0
        )
        confidence = max(0.0, min(1.0, _finite(analysis.get("confidence"))))
        weight = credibility * confidence * relevance
        if ai_direction and weight > 0:
            ai.setdefault(asset, []).append((published, ai_direction * weight, weight))
    return rules, ai


def _event_arrays(
    bar_times: pd.DatetimeIndex,
    events: list[tuple[pd.Timestamp, float, float]],
) -> np.ndarray:
    size = len(bar_times)
    scores = np.zeros(size, dtype="float64")
    if size == 0 or not events:
        return scores
    bar_ns = bar_times.asi8
    diff_signed = np.zeros(size + 1, dtype="float64")
    diff_weight = np.zeros(size + 1, dtype="float64")
    for published, signed, weight in events:
        event_ns = int(published.value)
        start = int(np.searchsorted(bar_ns, event_ns, side="left"))
        end = int(np.searchsorted(bar_ns, event_ns + WINDOW_NS, side="left"))
        if start >= size or end <= start:
            continue
        end = min(end, size)
        diff_signed[start] += signed
        diff_signed[end] -= signed
        diff_weight[start] += weight
        diff_weight[end] -= weight
    active_signed = np.cumsum(diff_signed[:-1])
    active_weight = np.cumsum(diff_weight[:-1])
    np.divide(active_signed, active_weight, out=scores, where=active_weight > 0)
    return np.clip(scores, -1.0, 1.0)


def _breadth(holdout: pd.DataFrame, times: pd.DatetimeIndex) -> np.ndarray:
    pivot = (
        holdout.pivot_table(
            index="open_time",
            columns="symbol",
            values="trend_regime",
            aggfunc="last",
        )
        .reindex(times)
        .ffill()
    )
    known = pivot.notna().sum(axis=1).clip(lower=1)
    bull = pivot.eq("bull").sum(axis=1)
    bear = pivot.eq("bear").sum(axis=1)
    return ((bull - bear) / known).fillna(0.0).to_numpy(dtype="float64")


def _macro_scores(database: Database, times: pd.DatetimeIndex) -> np.ndarray:
    start = times[0] - timedelta(days=10)
    end = times[-1]
    with database.session() as session:
        rows = session.execute(
            select(
                MacroObservation.observed_at,
                MacroObservation.series_id,
                MacroObservation.change_1d_pct,
            ).where(
                MacroObservation.series_id.in_(["dxy", "spx"]),
                MacroObservation.observed_at >= start.to_pydatetime(),
                MacroObservation.observed_at <= end.to_pydatetime(),
            )
        ).all()
    scores = np.zeros(len(times), dtype="float64")
    if not rows:
        return scores
    frame = pd.DataFrame(rows, columns=["observed_at", "series_id", "change_1d_pct"])
    frame["observed_at"] = pd.to_datetime(frame["observed_at"], utc=True)
    pivot = (
        frame.pivot_table(
            index="observed_at", columns="series_id", values="change_1d_pct", aggfunc="last"
        )
        .sort_index()
        .reindex(columns=["dxy", "spx"])
        .ffill()
    )
    if pivot.empty or "dxy" not in pivot or "spx" not in pivot:
        return scores
    reindexed = pivot.reindex(times, method="ffill")
    dxy = reindexed["dxy"].to_numpy(dtype="float64")
    spx = reindexed["spx"].to_numpy(dtype="float64")
    valid = np.isfinite(dxy) & np.isfinite(spx)
    scores[valid & (spx > 0) & (dxy < 0)] = 0.6
    scores[valid & (spx < 0) & (dxy > 0)] = -0.6
    return scores


@dataclass
class AssetSeries:
    symbol: str
    asset: str
    times: pd.DatetimeIndex
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    technical: np.ndarray
    atr_pct: np.ndarray
    p_long: np.ndarray
    p_short: np.ndarray
    trend_regime: np.ndarray
    news: np.ndarray
    ai_news: np.ndarray
    derivative: np.ndarray = field(default_factory=lambda: np.zeros(0))
    funding_rate: np.ndarray = field(default_factory=lambda: np.zeros(0))


def _build_assets(
    holdout: pd.DataFrame,
    database: Database,
    times: pd.DatetimeIndex,
    rules: dict[str, list[tuple[pd.Timestamp, float, float]]],
    ai: dict[str, list[tuple[pd.Timestamp, float, float]]],
) -> dict[str, AssetSeries]:
    with database.session() as session:
        metric_rows = session.execute(
            select(
                DerivativesMetric.symbol,
                DerivativesMetric.observed_at,
                DerivativesMetric.funding_rate,
                DerivativesMetric.long_short_ratio,
            ).where(
                DerivativesMetric.observed_at >= (times[0] - timedelta(days=1)).to_pydatetime(),
                DerivativesMetric.observed_at <= times[-1].to_pydatetime(),
            )
        ).all()
    metric_frame = pd.DataFrame(
        metric_rows, columns=["symbol", "observed_at", "funding_rate", "long_short_ratio"]
    )
    if not metric_frame.empty:
        metric_frame["observed_at"] = pd.to_datetime(metric_frame["observed_at"], utc=True)
        metric_frame = metric_frame.sort_values("observed_at")

    assets: dict[str, AssetSeries] = {}
    for symbol, group in holdout.groupby("symbol", sort=False):
        group = group.sort_values("open_time").reset_index(drop=True)
        bar_times = pd.DatetimeIndex(group["open_time"])
        asset = str(group["asset"].iloc[0]).upper()
        derivative = np.zeros(len(group), dtype="float64")
        funding_rate = np.zeros(len(group), dtype="float64")
        if not metric_frame.empty:
            metrics = metric_frame[metric_frame["symbol"] == symbol]
            if not metrics.empty:
                merged = pd.merge_asof(
                    pd.DataFrame({"time": bar_times}),
                    metrics[["observed_at", "funding_rate", "long_short_ratio"]],
                    left_on="time",
                    right_on="observed_at",
                    direction="backward",
                    tolerance=pd.Timedelta("12h"),
                )
                funding = merged["funding_rate"].fillna(0.0).to_numpy(dtype="float64")
                funding_rate = funding
                ratio = merged["long_short_ratio"].fillna(1.0).to_numpy(dtype="float64")
                ratio = np.where(ratio <= 0, 1.0, ratio)
                funding_component = np.clip(-funding / 0.0005, -1.0, 1.0)
                positioning_component = np.clip(-(ratio - 1.0) * 1.5, -1.0, 1.0)
                derivative = np.clip((funding_component + positioning_component) / 2.0, -1.0, 1.0)
        assets[symbol] = AssetSeries(
            symbol=symbol,
            asset=asset,
            times=bar_times,
            open=group["open"].to_numpy(dtype="float64"),
            high=group["high"].to_numpy(dtype="float64"),
            low=group["low"].to_numpy(dtype="float64"),
            close=group["close"].to_numpy(dtype="float64"),
            technical=group["technical_score"].to_numpy(dtype="float64"),
            atr_pct=group["atr_pct"].fillna(0.01).to_numpy(dtype="float64"),
            p_long=group["p_long"].to_numpy(dtype="float64"),
            p_short=group["p_short"].to_numpy(dtype="float64"),
            trend_regime=group["trend_regime"].fillna("unknown").astype(str).to_numpy(),
            news=_event_arrays(bar_times, rules.get(asset, [])),
            ai_news=_event_arrays(bar_times, ai.get(asset, [])),
            derivative=derivative,
            funding_rate=funding_rate,
        )
    return assets


@dataclass
class SimTrade:
    symbol: str
    asset: str
    side: str
    entry_time: pd.Timestamp
    entry_price: float
    quantity: float
    notional: float
    margin: float
    leverage: float
    stop_price: float
    take_profit_price: float
    time_stop_at: pd.Timestamp
    confidence: float
    reason: str
    fees: float = 0.0
    funding: float = 0.0
    exit_time: pd.Timestamp | None = None
    exit_price: float | None = None
    pnl: float = 0.0
    exit_reason: str = "open"


def _score(
    key: str,
    series: AssetSeries,
    index: int,
    breadth: float,
    macro: float,
) -> dict[str, Any] | None:
    technical = series.technical[index]
    if not math.isfinite(technical):
        return None
    return evaluate_strategy(
        key,
        technical=float(technical),
        derivative=float(series.derivative[index]),
        news=float(series.news[index]),
        ai_news=float(series.ai_news[index]),
        macro=macro,
        breadth=breadth,
        p_long=float(series.p_long[index]),
        p_short=float(series.p_short[index]),
        trend_regime=str(series.trend_regime[index]),
    )


def _summary(
    key: str,
    equity: float,
    starting: float,
    trades: list[SimTrade],
    positions: dict[str, SimTrade],
    curve: list[dict[str, Any]],
    fees: float,
    funding: float = 0.0,
    open_unrealized: float = 0.0,
) -> dict[str, Any]:
    wins = [trade for trade in trades if trade.pnl > 0]
    losses = [trade for trade in trades if trade.pnl < 0]
    gross_profit = sum(trade.pnl for trade in wins)
    gross_loss = -sum(trade.pnl for trade in losses)
    peak = starting
    max_drawdown = 0.0
    for point in curve:
        peak = max(peak, point["equity"])
        if peak > 0:
            max_drawdown = min(max_drawdown, (point["equity"] / peak - 1.0) * 100.0)
    longs = [trade for trade in trades if trade.side == "long"]
    shorts = [trade for trade in trades if trade.side == "short"]
    return {
        "key": key,
        "name": BOT_NAMES[key],
        "color": BOT_COLORS[key],
        "starting_balance": starting,
        "equity": round(equity, 2),
        "net_profit": round(equity - starting, 2),
        "return_pct": round((equity / starting - 1.0) * 100.0 if starting else 0.0, 4),
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(trades) * 100.0, 2) if trades else 0.0,
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss > 0 else None,
        "average_win": round(gross_profit / len(wins), 2) if wins else 0.0,
        "average_loss": round(-gross_loss / len(losses), 2) if losses else 0.0,
        "max_drawdown_pct": round(max_drawdown, 3),
        "fees_paid": round(fees, 2),
        "funding_paid": round(funding, 2),
        "long_trades": len(longs),
        "short_trades": len(shorts),
        "long_pnl": round(sum(trade.pnl for trade in longs), 2),
        "short_pnl": round(sum(trade.pnl for trade in shorts), 2),
        "open_positions": len(positions),
        "open_unrealized": round(open_unrealized, 2),
        "equity_curve": curve,
    }


def _simulate(
    key: str,
    assets: dict[str, AssetSeries],
    bar_indices: list[dict[str, int]],
    times: pd.DatetimeIndex,
    breadth: np.ndarray,
    macro: np.ndarray,
    settings: Settings,
) -> tuple[dict[str, Any], list[SimTrade]]:
    starting = settings.bots.starting_balance
    cash = starting
    fees_paid = 0.0
    funding_paid = 0.0
    positions: dict[str, SimTrade] = {}
    trades: list[SimTrade] = []
    curve: list[dict[str, Any]] = []
    last_exit: dict[str, pd.Timestamp] = {}
    day: Any = None
    day_start_equity = starting
    day_blocked = False
    strategy = STRATEGIES[key]
    fee_pct = settings.futures.taker_fee_pct
    slippage_bps = settings.futures.slippage_bps
    leverage = min(settings.bots.default_leverage, settings.bots.max_leverage)
    risk_pct = settings.bots.risk_per_trade_pct
    stride = max(1, len(times) // 500)

    def equity_now(bars: dict[str, int]) -> float:
        unrealized = 0.0
        for symbol, position in positions.items():
            index = bars.get(symbol)
            price = assets[symbol].close[index] if index is not None else position.entry_price
            direction = 1.0 if position.side == "long" else -1.0
            unrealized += (price - position.entry_price) * position.quantity * direction
        return cash + unrealized

    def close(position: SimTrade, price: float, stamp: pd.Timestamp, reason: str) -> None:
        nonlocal cash, fees_paid
        slip = price * slippage_bps / 10_000.0
        exit_price = price - slip if position.side == "long" else price + slip
        direction = 1.0 if position.side == "long" else -1.0
        gross = (exit_price - position.entry_price) * position.quantity * direction
        exit_fee = position.quantity * exit_price * fee_pct / 100.0
        net = gross - exit_fee
        if reason == "liquidation":
            net = max(net, -position.margin)
        cash += net
        fees_paid += exit_fee
        position.fees += exit_fee
        position.pnl = gross - position.fees - position.funding
        position.exit_price = exit_price
        position.exit_time = stamp
        position.exit_reason = reason
        positions.pop(position.symbol, None)
        last_exit[position.symbol] = stamp
        trades.append(position)

    for step, stamp in enumerate(times):
        bars = bar_indices[step]
        equity = equity_now(bars)
        today = stamp.date()
        if day != today:
            day = today
            day_start_equity = equity
            day_blocked = False
        if equity <= day_start_equity * (1.0 - settings.bots.daily_loss_limit_pct / 100.0):
            day_blocked = True

        if stamp.minute == 0 and stamp.hour % 8 == 0:
            for position in positions.values():
                if stamp <= position.entry_time:
                    continue
                index = bars.get(position.symbol)
                rate = assets[position.symbol].funding_rate[index] if index is not None else 0.0
                payment = position.notional * rate
                if position.side == "short":
                    payment = -payment
                cash -= payment
                funding_paid += payment
                position.funding += payment

        for symbol, position in list(positions.items()):
            index = bars.get(symbol)
            if index is None:
                continue
            series = assets[symbol]
            high = series.high[index]
            low = series.low[index]
            close_price = series.close[index]
            if position.side == "long":
                if low <= position.stop_price:
                    close(position, position.stop_price, stamp, "stop")
                    continue
                if high >= position.take_profit_price:
                    close(position, position.take_profit_price, stamp, "take_profit")
                    continue
            else:
                if high >= position.stop_price:
                    close(position, position.stop_price, stamp, "stop")
                    continue
                if low <= position.take_profit_price:
                    close(position, position.take_profit_price, stamp, "take_profit")
                    continue
            if stamp >= position.time_stop_at:
                close(position, close_price, stamp, "time_stop")

        signals: list[dict[str, Any]] = []
        for symbol, index in bars.items():
            series = assets[symbol]
            evaluated = _score(key, series, index, float(breadth[step]), float(macro[step]))
            if evaluated is None:
                continue
            signals.append(
                {
                    "symbol": symbol,
                    "asset": series.asset,
                    "side": evaluated["side"],
                    "score": evaluated["score"],
                    "confidence": evaluated["confidence"],
                    "price": float(series.close[index]),
                    "stop_distance": _clamp(
                        float(series.atr_pct[index]) * strategy.stop_atr_multiple,
                        strategy.min_stop_pct,
                        strategy.max_stop_pct,
                    ),
                }
            )
        signals.sort(key=lambda item: item["confidence"], reverse=True)
        signal_map = {item["symbol"]: item for item in signals}

        for position in list(positions.values()):
            candidate = signal_map.get(position.symbol)
            if (
                candidate is not None
                and candidate["side"] != position.side
                and candidate["confidence"] >= 0.25
            ):
                index = bars.get(position.symbol)
                if index is not None:
                    close(position, assets[position.symbol].close[index], stamp, "opposite_signal")

        if not day_blocked and equity > 0:
            equity = equity_now(bars)
            margin_used = sum(position.margin for position in positions.values())
            notional_used = sum(
                position.quantity * position.entry_price for position in positions.values()
            )
            opened_here = 0
            for candidate in signals:
                if opened_here >= settings.bots.max_new_per_cycle:
                    break
                symbol = candidate["symbol"]
                if symbol in positions:
                    continue
                exited = last_exit.get(symbol)
                if exited is not None and stamp - exited < timedelta(
                    minutes=settings.bots.cooldown_minutes
                ):
                    continue
                risk_budget = equity * risk_pct / 100.0
                notional = min(risk_budget / candidate["stop_distance"], equity * 1.5)
                margin = min(notional / leverage, equity * 0.2)
                if margin < 10:
                    continue
                available = cash - margin_used
                if margin > available:
                    continue
                if margin_used + margin > equity * settings.bots.max_total_margin_pct / 100.0:
                    continue
                if notional_used + notional > equity * settings.bots.max_notional_pct / 100.0:
                    continue
                price = candidate["price"]
                slip = price * slippage_bps / 10_000.0
                fill = price + slip if candidate["side"] == "long" else price - slip
                quantity = margin * leverage / fill
                notional = quantity * fill
                entry_fee = notional * fee_pct / 100.0
                cash -= entry_fee
                fees_paid += entry_fee
                stop_distance = candidate["stop_distance"]
                if candidate["side"] == "long":
                    stop = fill * (1.0 - stop_distance)
                    take_profit = fill * (1.0 + stop_distance * strategy.tp_multiple)
                else:
                    stop = fill * (1.0 + stop_distance)
                    take_profit = fill * (1.0 - stop_distance * strategy.tp_multiple)
                position = SimTrade(
                    symbol=symbol,
                    asset=candidate["asset"],
                    side=candidate["side"],
                    entry_time=stamp,
                    entry_price=fill,
                    quantity=quantity,
                    notional=notional,
                    margin=margin,
                    leverage=leverage,
                    stop_price=stop,
                    take_profit_price=take_profit,
                    time_stop_at=stamp + timedelta(minutes=strategy.time_stop_minutes),
                    confidence=candidate["confidence"],
                    reason=f"score {candidate['score']:+.3f}",
                    fees=entry_fee,
                )
                positions[symbol] = position
                margin_used += margin
                notional_used += notional
                opened_here += 1

        equity = equity_now(bars)
        if step % stride == 0 or step == len(times) - 1:
            curve.append(
                {
                    "time": stamp.isoformat(),
                    "equity": round(equity, 2),
                }
            )

    final_equity = equity_now(bar_indices[-1])
    final_bars = bar_indices[-1]
    open_unrealized = 0.0
    for symbol, position in positions.items():
        index = final_bars.get(symbol)
        price = assets[symbol].close[index] if index is not None else position.entry_price
        direction = 1.0 if position.side == "long" else -1.0
        open_unrealized += (price - position.entry_price) * position.quantity * direction
    summary = _summary(
        key,
        final_equity,
        starting,
        trades,
        positions,
        curve,
        fees_paid,
        funding_paid,
        open_unrealized,
    )
    return summary, trades


def run_bot_backtest(
    settings: Settings,
    database: Database,
    *,
    model_version: str | None = None,
) -> dict[str, Any]:
    info = _nearest_holdout(database, model_version)
    holdout = _load_holdout(info["holdout_path"])
    times = pd.DatetimeIndex(sorted(holdout["open_time"].unique()))
    breadth = _breadth(holdout, times)
    macro = _macro_scores(database, times)
    rules, ai = _news_events(database, times[0], times[-1])
    assets = _build_assets(holdout, database, times, rules, ai)
    pointers = {symbol: 0 for symbol in assets}
    bar_indices: list[dict[str, int]] = []
    for stamp in times:
        bars: dict[str, int] = {}
        stamp_ns = stamp.value
        for symbol, series in assets.items():
            index = pointers[symbol]
            if index < len(series.times) and series.times[index].value == stamp_ns:
                bars[symbol] = index
                pointers[symbol] = index + 1
        bar_indices.append(bars)

    summaries = []
    trade_logs = {}
    for key in BOT_KEYS:
        summary, trades = _simulate(key, assets, bar_indices, times, breadth, macro, settings)
        summaries.append(summary)
        trade_logs[key] = [
            {
                "symbol": trade.symbol,
                "side": trade.side,
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat() if trade.exit_time else None,
                "entry_price": round(trade.entry_price, 6),
                "exit_price": round(trade.exit_price, 6) if trade.exit_price else None,
                "pnl": round(trade.pnl, 2),
                "return_pct": round((trade.pnl / trade.margin * 100.0) if trade.margin else 0.0, 3),
                "reason": trade.exit_reason,
                "confidence": round(trade.confidence, 3),
            }
            for trade in trades[-200:]
        ]

    result = {
        "as_of": datetime.now(UTC).isoformat(),
        "model_version": info["model_version"],
        "holdout_start": times[0].isoformat(),
        "holdout_end": times[-1].isoformat(),
        "bars": len(times),
        "assets": len(assets),
        "news_events": sum(len(items) for items in rules.values()),
        "ai_events": sum(len(items) for items in ai.values()),
        "starting_balance": settings.bots.starting_balance,
        "risk_per_trade_pct": settings.bots.risk_per_trade_pct,
        "leverage": settings.bots.default_leverage,
        "time_stop_minutes": settings.bots.time_stop_minutes,
        "bots": summaries,
        "trades": trade_logs,
        "live_only": [
            "Order-book depth imbalance veto (live execution overlay)",
            "BTC/ETH on-chain activity veto (limited coverage)",
        ],
        "disclaimer": (
            "Model holdout replay. The 3-class model never trained on these dates, but the "
            "strategy thresholds were selected on this window. Treat this as a screening test; "
            "the live seven-day paper run is the real check. Past results do not guarantee profit."
        ),
    }
    output = settings.resolve_path("data/bot_backtest.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    logger.info(
        "Bot backtest saved to %s: %s",
        output,
        {summary["key"]: summary["net_profit"] for summary in summaries},
    )
    return result


def latest_bot_backtest(settings: Settings) -> dict[str, Any] | None:
    path = settings.resolve_path("data/bot_backtest.json")
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
