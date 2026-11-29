"""Autonomous paper-futures bot traders using the combined intelligence stack."""

from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.api import queries
from nexus.core.settings import Settings
from nexus.execution.brackets import (
    BracketError,
    break_even_price,
    resolve_bracket,
    unlock_break_even,
    validate_liquidation_guard,
)
from nexus.execution.ev_gate import evaluate_ev
from nexus.execution.futures_paper import _liquidation_price
from nexus.execution.strategies import (
    BOT_TIMEFRAMES,
    STRATEGIES,
    TICK_MAX_POSITIONS,
    TIMEFRAME_HOLD_MINUTES,
    evaluate_strategy,
    normalize_strategy_key,
)
from nexus.intelligence.signals import _derivatives_score, _news_scores
from nexus.quant.model import latest_directional_predictions
from nexus.storage.db import Database
from nexus.storage.models import (
    BotAccount,
    BotDecision,
    BotPosition,
    BotSnapshot,
    DirectionalModelRun,
    EvDecision,
    NewsEvent,
    NewsEventAsset,
    OnchainMetric,
)

logger = logging.getLogger(__name__)

BOT_DEFS = [
    ("momentum", "Momentum Rules", "momentum"),
    ("sentiment", "Event & Sentiment", "sentiment"),
    ("ensemble", "Ensemble ML", "ensemble"),
]

_ORDERBOOK_CACHE: dict[str, tuple[float, float | None]] = {}


def _orderbook_imbalance(settings: Settings, symbol: str) -> float | None:
    """Live bid/ask depth imbalance; a live-only execution overlay."""
    now = time.monotonic()
    cached = _ORDERBOOK_CACHE.get(symbol)
    if cached is not None and cached[0] > now:
        return cached[1]
    imbalance: float | None = None
    try:
        response = httpx.get(
            f"{settings.futures.mark_base_url.rstrip('/')}/fapi/v1/depth",
            params={"symbol": symbol.replace("/", ""), "limit": 20},
            headers={"User-Agent": "nexus-crypto-ai/0.1.0 (paper bots)"},
            timeout=0.8,
        )
        response.raise_for_status()
        payload = response.json()
        bids = sum(float(row[1]) for row in payload.get("bids", [])[:20])
        asks = sum(float(row[1]) for row in payload.get("asks", [])[:20])
        if bids + asks > 0:
            imbalance = (bids - asks) / (bids + asks)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        imbalance = None
    _ORDERBOOK_CACHE[symbol] = (now + 15.0, imbalance)
    return imbalance


def ensure_bots(settings: Settings, database: Database) -> list[BotAccount]:
    with database.session() as session:
        existing = {account.key: account for account in session.scalars(select(BotAccount)).all()}
        latest_model = session.scalar(
            select(DirectionalModelRun.model_version)
            .order_by(DirectionalModelRun.created_at.desc())
            .limit(1)
        )
        for key, name, strategy in BOT_DEFS:
            if key in existing:
                existing[key].strategy = strategy
                if existing[key].timeframe not in BOT_TIMEFRAMES:
                    existing[key].timeframe = "1m"
                if key == "ensemble" and latest_model:
                    existing[key].model_version = latest_model
                continue
            session.add(
                BotAccount(
                    key=key,
                    name=name,
                    strategy=strategy,
                    model_version=latest_model if key == "ensemble" else None,
                    starting_balance=settings.bots.starting_balance,
                    cash=settings.bots.starting_balance,
                    enabled=False,
                )
            )
        session.flush()
        return list(session.scalars(select(BotAccount).order_by(BotAccount.id)).all())


def _ai_news_scores(session: Session) -> dict[str, float]:
    since = datetime.now(UTC) - timedelta(days=3)
    rows = session.execute(
        select(NewsEvent, NewsEventAsset)
        .join(NewsEventAsset, NewsEventAsset.event_id == NewsEvent.event_id)
        .where(NewsEvent.published_at >= since, NewsEvent.analysis_status == "ai")
    ).all()
    totals: dict[str, float] = {}
    weights: dict[str, float] = {}
    for event, link in rows:
        try:
            analysis = json.loads(event.analysis_json or "{}")
        except (TypeError, ValueError):
            continue
        direction = str(analysis.get("direction", "")).lower()
        sign = {"bullish": 1.0, "bearish": -1.0}.get(direction, 0.0)
        if sign == 0:
            continue
        confidence = max(0.0, min(1.0, float(analysis.get("confidence", 0.0))))
        weight = max(0.0, event.credibility) * confidence * max(0.0, link.relevance)
        if weight <= 0:
            continue
        asset = link.asset.upper()
        totals[asset] = totals.get(asset, 0.0) + sign * weight
        weights[asset] = weights.get(asset, 0.0) + weight
    return {asset: totals[asset] / weights[asset] for asset in totals if weights.get(asset)}


def _macro_score(regime: str) -> float:
    return {"risk-on": 0.6, "risk-off": -0.6, "mixed": 0.0}.get(regime, 0.0)


def _onchain_scores(session: Session) -> dict[str, float]:
    """Mild BTC/ETH activity score; other assets stay neutral until coverage exists."""
    since = datetime.now(UTC) - timedelta(days=10)
    rows = (
        session.execute(
            select(OnchainMetric).where(
                OnchainMetric.asset.in_(["BTC", "ETH"]),
                OnchainMetric.observed_at >= since,
            )
        )
        .scalars()
        .all()
    )
    grouped: dict[tuple[str, str], list[OnchainMetric]] = {}
    for row in rows:
        grouped.setdefault((row.asset.upper(), row.metric), []).append(row)
    changes: dict[str, list[float]] = {}
    for (asset, _metric), items in grouped.items():
        items.sort(key=lambda item: item.observed_at)
        latest = items[-1]
        target = latest.observed_at - timedelta(days=7)
        prior = min(items, key=lambda item: abs((item.observed_at - target).total_seconds()))
        if prior.value <= 0 or prior is latest:
            continue
        change = latest.value / prior.value - 1.0
        changes.setdefault(asset, []).append(max(-0.5, min(0.5, change)))
    return {
        asset: max(-1.0, min(1.0, sum(values) / len(values) * 4.0))
        for asset, values in changes.items()
        if values
    }


def intelligence_snapshot(
    session: Session,
    settings: Settings,
    database: Database,
    *,
    timeframe: str | None = None,
    microstructure: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    rows = queries.futures_market_rows(session, settings, timeframe=timeframe)
    macro = queries.macro_summary(session)
    news = _news_scores(session)
    ai_news = _ai_news_scores(session)
    onchain = _onchain_scores(session)
    derivatives = queries.latest_derivatives(session)
    directional = latest_directional_predictions(database)["rows"]
    directional_map = {row["asset"]: row for row in directional}
    bull = sum(1 for row in rows if row.get("trend_regime") == "bull")
    bear = sum(1 for row in rows if row.get("trend_regime") == "bear")
    breadth = (bull - bear) / max(1, len(rows))
    return {
        "rows": rows,
        "macro": macro,
        "macro_score": _macro_score(macro["regime"]),
        "news": news,
        "ai_news": ai_news,
        "onchain": onchain,
        "derivatives": derivatives,
        "directional": directional_map,
        "breadth": breadth,
        "microstructure": microstructure or {},
    }


def _market_prices(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    symbols: set[str],
) -> dict[str, float]:
    quotes = feed.quotes() if feed is not None else {}
    spot = queries.latest_snapshots(session)
    prices: dict[str, float] = {}
    for symbol in symbols:
        quote = quotes.get(symbol)
        if quote is not None and quote.mark_price > 0:
            prices[symbol] = quote.mark_price
            continue
        snapshot = spot.get(symbol)
        if snapshot is not None and snapshot.last_price > 0:
            prices[symbol] = float(snapshot.last_price)
    return prices


def _positions(session: Session, account_id: int) -> list[BotPosition]:
    return list(
        session.scalars(
            select(BotPosition)
            .where(BotPosition.account_id == account_id, BotPosition.status == "open")
            .order_by(BotPosition.entry_time.desc())
        ).all()
    )


def _account_state(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    account: BotAccount,
) -> dict[str, Any]:
    positions = _positions(session, account.id)
    prices = _market_prices(session, settings, feed, {p.symbol for p in positions})
    unrealized = 0.0
    margin_used = 0.0
    for position in positions:
        price = prices.get(position.symbol, position.entry_price)
        direction = 1.0 if position.side == "long" else -1.0
        unrealized += (price - position.entry_price) * position.quantity * direction
        margin_used += position.margin
    equity = account.cash + unrealized
    today = datetime.now(UTC).date().isoformat()
    if account.day_date != today or account.day_start_equity <= 0:
        account.day_date = today
        account.day_start_equity = equity
    return {
        "cash": account.cash,
        "equity": equity,
        "available_margin": account.cash - margin_used,
        "margin_used": margin_used,
        "unrealized_pnl": unrealized,
        "realized_pnl": account.realized_pnl,
        "fees_paid": account.fees_paid,
        "funding_paid": account.funding_paid,
        "open_positions": len(positions),
        "prices": prices,
        "positions": positions,
    }


def _risk_ok(
    settings: Settings,
    account: BotAccount,
    state: dict[str, Any],
    notional: float,
    margin: float,
) -> tuple[bool, str]:
    if settings.resolve_path(settings.futures.kill_switch_file).exists():
        return False, "Kill switch active"
    equity = float(state["equity"])
    if equity <= 0:
        return False, "Account equity exhausted"
    if margin > float(state["available_margin"]):
        return False, "Insufficient available margin"
    if float(state["margin_used"]) + margin > equity * settings.bots.max_total_margin_pct / 100:
        return False, "Margin cap reached"
    current_notional = sum(p.notional for p in state["positions"])
    if current_notional + notional > equity * settings.bots.max_notional_pct / 100:
        return False, "Notional cap reached"
    if account.day_start_equity > 0:
        loss = (account.day_start_equity - equity) / account.day_start_equity
        if loss >= settings.bots.daily_loss_limit_pct / 100:
            return False, "Daily loss limit reached"
    return True, ""


def _signal_for(
    key: str,
    row: dict[str, Any],
    snapshot: dict[str, Any],
    settings: Settings,
) -> dict[str, Any] | None:
    asset = str(row["base"]).upper()
    technical = float(row["technical_score"]) if row.get("technical_score") is not None else None
    if technical is None:
        return None
    derivatives = snapshot["derivatives"].get(row["symbol"])
    derivative = _derivatives_score(derivatives) if derivatives is not None else 0.0
    news = snapshot["news"].get(asset, 0.0)
    ai_news = snapshot["ai_news"].get(asset, 0.0)
    onchain = snapshot["onchain"].get(asset, 0.0)
    macro = snapshot["macro_score"]
    breadth = snapshot["breadth"]
    directional = snapshot["directional"].get(asset)
    p_long = float(directional["p_long"]) if directional else 0.0
    p_short = float(directional["p_short"]) if directional else 0.0
    micro = snapshot.get("microstructure", {}).get(row["symbol"], {})
    micro_samples = int(micro.get("samples", 0) or 0)
    if micro_samples >= 5:
        if float(micro.get("spread_bps", 0.0)) > settings.bots.max_spread_bps:
            return None
        book_imbalance = float(micro.get("book_imbalance", 0.0))
        trade_imbalance = float(micro.get("trade_imbalance_5s", 0.0))
        if book_imbalance < -0.6 and technical > 0:
            return None
        if book_imbalance > 0.6 and technical < 0:
            return None
        if trade_imbalance < -0.8 and technical > 0:
            return None
        if trade_imbalance > 0.8 and technical < 0:
            return None
    evaluated = evaluate_strategy(
        key,
        technical=technical,
        derivative=derivative,
        news=news,
        ai_news=ai_news,
        macro=macro,
        breadth=breadth,
        p_long=p_long,
        p_short=p_short,
        trend_regime=str(row.get("trend_regime", "unknown")),
    )
    if evaluated is None:
        return None
    side = evaluated["side"]
    score = evaluated["score"]
    p_win = p_long if side == "long" else p_short
    if p_win <= 0:
        p_win = 0.5
    if onchain < -0.5 and side == "long":
        return None
    if onchain > 0.5 and side == "short":
        return None
    spread = row.get("spread_bps")
    if spread is not None and float(spread) > settings.bots.max_spread_bps:
        return None
    atr_pct = row.get("atr_pct") or 0.01
    params = STRATEGIES[normalize_strategy_key(key)]
    stop_distance = max(
        params.min_stop_pct,
        min(params.max_stop_pct, float(atr_pct) * params.stop_atr_multiple),
    )
    return {
        "symbol": row["symbol"],
        "asset": asset,
        "side": side,
        "score": score,
        "confidence": abs(score),
        "p_win": p_win,
        "bracket_preset": "volatility_scaled",
        "microstructure": micro,
        "microstructure_score": float(micro.get("microstructure_score", 0.0) or 0.0),
        "price": row.get("price"),
        "technical": technical,
        "news": news,
        "ai_news": ai_news,
        "onchain": onchain,
        "derivative": derivative,
        "macro": macro,
        "breadth": breadth,
        "directional": directional,
        "stop_distance": stop_distance,
        "atr_pct": float(atr_pct),
        "reasons": [
            f"technical {technical:+.2f}",
            f"news {news:+.2f}",
            f"AI news {ai_news:+.2f}",
            f"on-chain {onchain:+.2f}",
            f"derivatives {derivative:+.2f}",
            f"macro {macro:+.2f}",
        ],
    }


def strategy_signals(
    key: str,
    snapshot: dict[str, Any],
    settings: Settings,
) -> list[dict[str, Any]]:
    signals = []
    for row in snapshot["rows"]:
        signal = _signal_for(key, row, snapshot, settings)
        if signal is not None:
            signals.append(signal)
    signals.sort(key=lambda item: item["confidence"], reverse=True)
    return signals


def tick_scalper_signals(
    feed: FuturesMarkFeed | None,
    settings: Settings,
    microstructure: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """1s tick-momentum entries for the high-frequency timeframe."""
    if feed is None:
        return []
    micro_map = microstructure or {}
    allowed = (
        {symbol.upper() for symbol in settings.futures.symbols}
        if settings.futures.symbols
        else {symbol.upper() for symbol in settings.streaming.symbols}
    )
    signals: list[dict[str, Any]] = []
    for symbol, quote in feed.quotes().items():
        if allowed and symbol.upper() not in allowed:
            continue
        history = feed.history(symbol, 12)
        if len(history) < 5:
            continue
        prices = [price for _, price in history]
        if prices[0] <= 0:
            continue
        change = prices[-1] / prices[0] - 1.0
        if abs(change) < 0.0002:
            continue
        technical = max(-1.0, min(1.0, change / 0.002))
        side = "long" if change > 0 else "short"
        micro = micro_map.get(symbol, {})
        if int(micro.get("samples", 0) or 0) >= 5:
            if float(micro.get("spread_bps", 0.0)) > settings.bots.max_spread_bps:
                continue
            book_imbalance = float(micro.get("book_imbalance", 0.0))
            trade_imbalance = float(micro.get("trade_imbalance_5s", 0.0))
            if side == "long" and book_imbalance < -0.6:
                continue
            if side == "short" and book_imbalance > 0.6:
                continue
            if side == "long" and trade_imbalance < -0.8:
                continue
            if side == "short" and trade_imbalance > 0.8:
                continue
        signals.append(
            {
                "symbol": symbol,
                "asset": symbol.split("/")[0].upper(),
                "side": side,
                "score": technical,
                "confidence": abs(technical),
                "price": quote.mark_price,
                "technical": technical,
                "news": 0.0,
                "ai_news": 0.0,
                "onchain": 0.0,
                "derivative": 0.0,
                "macro": 0.0,
                "breadth": 0.0,
                "directional": None,
                "stop_distance": 0.003,
                "p_win": min(0.9, 0.5 + 0.25 * abs(technical)),
                "bracket_preset": "scalp_05",
                "microstructure": micro,
                "microstructure_score": float(micro.get("microstructure_score", 0.0) or 0.0),
                "reasons": [f"tick momentum {change * 100:+.3f}% over {len(prices)} marks"],
            }
        )
    signals.sort(key=lambda item: item["confidence"], reverse=True)
    return signals


def _maker_limit_fill(side: str, micro: dict[str, Any]) -> tuple[float, bool]:
    best_bid = float(micro.get("best_bid", 0.0) or 0.0)
    best_ask = float(micro.get("best_ask", 0.0) or 0.0)
    last_trade = float(micro.get("last_trade_price", 0.0) or 0.0)
    if best_bid <= 0 or best_ask <= 0 or last_trade <= 0:
        return 0.0, False
    if side == "long":
        return best_bid, last_trade <= best_bid
    return best_ask, last_trade >= best_ask


def _open_position(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    account: BotAccount,
    signal: dict[str, Any],
) -> BotPosition | None:
    state = _account_state(session, settings, feed, account)
    price = signal.get("price")
    quote = feed.quote(signal["symbol"]) if feed is not None else None
    if quote is not None and quote.mark_price > 0:
        price = quote.mark_price
    if price is None or price <= 0:
        return None
    is_tick = account.timeframe == "1s"
    imbalance = None if is_tick else _orderbook_imbalance(settings, signal["symbol"])
    if imbalance is not None:
        if signal["side"] == "long" and imbalance < -0.35:
            return None
        if signal["side"] == "short" and imbalance > 0.35:
            return None
    signal["orderbook_imbalance"] = imbalance
    micro = signal.get("microstructure") or {}
    execution_mode = settings.bots.execution_mode
    maker_limit = 0.0
    maker_fill = False
    if execution_mode != "taker":
        maker_limit, maker_fill = _maker_limit_fill(signal["side"], micro)
    if maker_fill:
        entry_mode = "maker"
    elif execution_mode == "maker_post_only":
        session.add(
            BotDecision(
                account_id=account.id,
                symbol=signal["symbol"],
                action="maker_miss",
                confidence=signal["confidence"],
                reason="Post-only maker order would not fill",
            )
        )
        return None
    elif execution_mode == "maker_then_taker":
        entry_mode = "taker_fallback"
    else:
        entry_mode = "taker"
    entry_fee_pct = (
        settings.futures.maker_fee_pct if entry_mode == "maker" else settings.futures.taker_fee_pct
    )
    entry_slippage_bps = 0.0 if entry_mode == "maker" else settings.futures.slippage_bps
    signal["entry_mode"] = entry_mode
    signal["maker_fill"] = maker_fill
    strategy = STRATEGIES.get(normalize_strategy_key(account.strategy))
    tp_multiple = strategy.tp_multiple if strategy else 1.0
    base_time_stop = strategy.time_stop_minutes if strategy else settings.bots.time_stop_minutes
    preset = str(signal.get("bracket_preset", "volatility_scaled"))
    hold_seconds = (
        300
        if preset == "scalp_05"
        else 120
        if preset == "scalp_03"
        else TIMEFRAME_HOLD_MINUTES.get(account.timeframe, base_time_stop) * 60
    )
    try:
        provisional = resolve_bracket(
            side=signal["side"],
            entry_price=price,
            preset=preset,
            atr_pct=float(signal.get("atr_pct", 0.0025)) * 100.0,
            tp_multiple=tp_multiple,
            stop_atr_multiple=strategy.stop_atr_multiple if strategy else 8.0,
            min_stop_pct=(strategy.min_stop_pct * 100.0) if strategy else 2.0,
            max_stop_pct=(strategy.max_stop_pct * 100.0) if strategy else 3.0,
            max_hold_seconds=hold_seconds,
        )
    except BracketError as exc:
        session.add(
            BotDecision(
                account_id=account.id,
                symbol=signal["symbol"],
                action="bracket_reject",
                confidence=signal["confidence"],
                reason=str(exc)[:300],
            )
        )
        return None

    ev = evaluate_ev(
        p_win=float(signal.get("p_win", 0.5)),
        tp_pct=provisional.tp_pct,
        stop_pct=provisional.stop_pct,
        hold_minutes=provisional.max_hold_seconds / 60.0,
        config=settings.ev_gate,
        entry_fee_pct=entry_fee_pct,
        exit_fee_pct=settings.futures.taker_fee_pct,
        slippage_bps=entry_slippage_bps,
        funding_rate_pct=(quote.funding_rate * 100.0) if quote is not None else 0.0,
        require_probability_edge=(
            account.timeframe in settings.ev_gate.require_probability_edge_timeframes
        ),
    )
    minute_key = datetime.now(UTC).strftime("%Y%m%d%H%M")
    should_log_ev = account.last_ev_log_minute != minute_key if is_tick else True
    if should_log_ev:
        session.add(
            EvDecision(
                account_id=account.id,
                symbol=signal["symbol"],
                timeframe=account.timeframe,
                strategy=account.strategy,
                side=signal["side"],
                p_win=ev.p_win,
                tp_pct=ev.tp_pct,
                stop_pct=ev.stop_pct,
                hold_minutes=ev.hold_minutes,
                expected_gross_pct=ev.expected_gross_pct,
                cost_pct=ev.cost_pct,
                net_edge_pct=ev.net_edge_pct,
                min_required_edge_pct=ev.min_required_edge_pct,
                tp_cost_multiple=ev.tp_cost_multiple,
                accepted=ev.accepted,
                reason=ev.reason,
                bracket_preset=preset,
            )
        )
        if is_tick:
            account.last_ev_log_minute = minute_key
    if not ev.accepted:
        return None

    equity = float(state["equity"])
    risk_pct = 0.05 if is_tick else settings.bots.risk_per_trade_pct
    risk_budget = equity * risk_pct / 100
    stop_fraction = max(0.0001, provisional.stop_pct / 100.0)
    notional = min(
        risk_budget / stop_fraction,
        equity * (0.5 if is_tick else 1.5),
    )
    leverage = min(settings.bots.default_leverage, settings.bots.max_leverage)
    margin = notional / leverage
    margin = min(margin, equity * (0.05 if is_tick else 0.2))
    if margin < 10:
        return None
    ok, reason = _risk_ok(settings, account, state, notional, margin)
    if not ok:
        return None
    try:
        validate_liquidation_guard(
            provisional,
            leverage=leverage,
            maintenance_margin_pct=settings.futures.maintenance_margin_pct,
            max_fraction=settings.ev_gate.max_stop_fraction_of_liquidation,
        )
    except BracketError as exc:
        session.add(
            BotDecision(
                account_id=account.id,
                symbol=signal["symbol"],
                action="bracket_reject",
                confidence=signal["confidence"],
                reason=str(exc)[:300],
            )
        )
        return None
    if entry_mode == "maker" and maker_limit > 0:
        fill = maker_limit
    else:
        slippage = price * settings.futures.slippage_bps / 10_000.0
        fill = price + slippage if signal["side"] == "long" else price - slippage
    quantity = margin * leverage / fill
    notional = quantity * fill
    fee = notional * entry_fee_pct / 100
    account.cash -= fee
    account.realized_pnl -= fee
    account.fees_paid += fee
    bracket = resolve_bracket(
        side=signal["side"],
        entry_price=fill,
        preset=preset,
        atr_pct=float(signal.get("atr_pct", 0.0025)) * 100.0,
        tp_multiple=tp_multiple,
        stop_atr_multiple=strategy.stop_atr_multiple if strategy else 8.0,
        min_stop_pct=(strategy.min_stop_pct * 100.0) if strategy else 2.0,
        max_stop_pct=(strategy.max_stop_pct * 100.0) if strategy else 3.0,
        max_hold_seconds=hold_seconds,
    )
    liquidation = _liquidation_price(
        signal["side"], fill, leverage, settings.futures.maintenance_margin_pct
    )
    time_stop_delta = timedelta(seconds=bracket.max_hold_seconds)
    position = BotPosition(
        account_id=account.id,
        bracket_id=bracket.bracket_id,
        entry_mode=entry_mode,
        symbol=signal["symbol"],
        side=signal["side"],
        quantity=quantity,
        entry_price=fill,
        notional=notional,
        margin=margin,
        leverage=leverage,
        stop_price=bracket.stop_price,
        take_profit_price=bracket.take_profit_price,
        liquidation_price=liquidation,
        time_stop_at=datetime.now(UTC) + time_stop_delta,
        status="open",
        fees_paid=fee,
        entry_confidence=signal["confidence"],
        ev_net_edge_pct=ev.net_edge_pct,
        ev_cost_pct=ev.cost_pct,
        ev_tp_cost_multiple=ev.tp_cost_multiple,
        ev_reason=ev.reason,
        reason="; ".join(signal["reasons"]),
    )
    session.add(position)
    session.flush()
    session.add(
        BotDecision(
            account_id=account.id,
            symbol=signal["symbol"],
            action=f"open_{signal['side']}",
            confidence=signal["confidence"],
            reason="; ".join(signal["reasons"]),
            sources_json=json.dumps(
                {
                    "technical": signal["technical"],
                    "news": signal["news"],
                    "ai_news": signal["ai_news"],
                    "derivatives": signal["derivative"],
                    "macro": signal["macro"],
                    "breadth": signal["breadth"],
                    "directional": signal["directional"],
                    "onchain": signal.get("onchain"),
                    "orderbook_imbalance": signal.get("orderbook_imbalance"),
                    "p_win": ev.p_win,
                    "bracket_id": bracket.bracket_id,
                    "bracket_preset": bracket.preset,
                    "entry_mode": entry_mode,
                    "maker_fill": maker_fill,
                    "microstructure": micro,
                    "ev_expected_gross_pct": ev.expected_gross_pct,
                    "ev_cost_pct": ev.cost_pct,
                    "ev_net_edge_pct": ev.net_edge_pct,
                    "ev_reason": ev.reason,
                }
            ),
        )
    )
    return position


def _close_position(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    position: BotPosition,
    *,
    reason: str,
) -> None:
    account = session.get(BotAccount, position.account_id)
    if account is None or position.status != "open":
        return
    state = _account_state(session, settings, feed, account)
    price = state["prices"].get(position.symbol, position.entry_price)
    exit_mode = "maker" if reason == "take_profit" and settings.bots.maker_tp else "taker"
    if exit_mode == "maker":
        exit_price = price
        exit_fee = position.quantity * exit_price * settings.futures.maker_fee_pct / 100
    else:
        slippage = price * settings.futures.slippage_bps / 10_000.0
        exit_price = price - slippage if position.side == "long" else price + slippage
        exit_fee = position.quantity * exit_price * settings.futures.taker_fee_pct / 100
    direction = 1.0 if position.side == "long" else -1.0
    gross = (exit_price - position.entry_price) * position.quantity * direction
    net = gross - exit_fee
    if reason == "liquidation":
        net = max(net, -position.margin)
    account.cash += net
    account.realized_pnl += net
    account.fees_paid += exit_fee
    position.status = "closed"
    position.exit_price = exit_price
    position.exit_time = datetime.now(UTC)
    position.exit_reason = reason
    position.exit_mode = exit_mode
    position.fees_paid += exit_fee
    position.realized_pnl = gross - position.fees_paid - position.funding_paid
    session.add(
        BotDecision(
            account_id=account.id,
            symbol=position.symbol,
            action=f"close_{reason}",
            confidence=1.0,
            reason=f"{reason} net {net:+.2f}",
        )
    )


def _funding_boundaries(start: datetime, end: datetime) -> list[datetime]:
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    if start >= end:
        return []
    boundary = start.replace(minute=0, second=0, microsecond=0)
    if boundary <= start:
        boundary += timedelta(hours=1)
    while boundary.hour % 8 != 0:
        boundary += timedelta(hours=1)
    boundaries: list[datetime] = []
    while boundary <= end:
        boundaries.append(boundary)
        boundary += timedelta(hours=8)
    return boundaries


def _apply_funding(
    account: BotAccount,
    position: BotPosition,
    quote: Any,
    now: datetime,
) -> None:
    rate = float(getattr(quote, "funding_rate", 0.0) or 0.0)
    if rate == 0.0:
        return
    start = position.last_funding_at or position.entry_time
    boundaries = _funding_boundaries(start, now)
    if not boundaries:
        return
    payment = position.notional * rate * len(boundaries)
    if position.side == "short":
        payment = -payment
    account.cash -= payment
    account.realized_pnl -= payment
    account.funding_paid += payment
    position.funding_paid += payment
    position.last_funding_at = now


def _check_exits(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    account: BotAccount,
) -> None:
    state = _account_state(session, settings, feed, account)
    now = datetime.now(UTC)
    quotes = feed.quotes() if feed is not None else {}
    for position in list(state["positions"]):
        quote = quotes.get(position.symbol)
        if quote is not None:
            _apply_funding(account, position, quote, now)
        price = state["prices"].get(position.symbol)
        if price is None:
            continue
        if (position.side == "long" and price <= position.liquidation_price) or (
            position.side == "short" and price >= position.liquidation_price
        ):
            _close_position(session, settings, feed, position, reason="liquidation")
            continue
        strategy = STRATEGIES.get(normalize_strategy_key(account.strategy))
        break_even_r = strategy.break_even_r if strategy else 0.5
        cost_pct = (
            settings.futures.taker_fee_pct * 2.0 + settings.futures.slippage_bps / 100.0 * 2.0
        )
        if unlock_break_even(
            position.side,
            position.entry_price,
            position.take_profit_price,
            price,
            break_even_r,
        ):
            target_stop = break_even_price(position.side, position.entry_price, cost_pct)
            moved = (position.side == "long" and position.stop_price < target_stop < price) or (
                position.side == "short" and position.stop_price > target_stop > price
            )
            if moved:
                position.stop_price = target_stop
                session.add(
                    BotDecision(
                        account_id=account.id,
                        symbol=position.symbol,
                        action="move_break_even",
                        confidence=1.0,
                        reason=f"Stop moved to break-even {target_stop:.8f}",
                    )
                )
        if (position.side == "long" and price <= position.stop_price) or (
            position.side == "short" and price >= position.stop_price
        ):
            _close_position(session, settings, feed, position, reason="stop")
            continue
        if (position.side == "long" and price >= position.take_profit_price) or (
            position.side == "short" and price <= position.take_profit_price
        ):
            _close_position(session, settings, feed, position, reason="take_profit")
            continue
        if now >= (
            position.time_stop_at
            if position.time_stop_at.tzinfo is not None
            else position.time_stop_at.replace(tzinfo=UTC)
        ):
            _close_position(session, settings, feed, position, reason="time_stop")


def _snapshot(
    session: Session, settings: Settings, feed: FuturesMarkFeed | None, account: BotAccount
) -> None:
    state = _account_state(session, settings, feed, account)
    latest = session.scalar(
        select(BotSnapshot)
        .where(BotSnapshot.account_id == account.id)
        .order_by(BotSnapshot.created_at.desc())
        .limit(1)
    )
    if latest is not None:
        created = latest.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        if (datetime.now(UTC) - created).total_seconds() < 60:
            return
    session.add(
        BotSnapshot(
            account_id=account.id,
            cash=float(state["cash"]),
            equity=float(state["equity"]),
            margin_used=float(state["margin_used"]),
            realized_pnl=float(state["realized_pnl"]),
            unrealized_pnl=float(state["unrealized_pnl"]),
            open_positions=int(state["open_positions"]),
        )
    )


def run_bots(
    settings: Settings,
    database: Database,
    feed: FuturesMarkFeed | None,
    *,
    streaming: Any | None = None,
    only_timeframe: str | None = None,
    exclude_timeframe: str | None = None,
) -> dict[str, int]:
    if not settings.bots.enabled:
        return {"accounts": 0, "opened": 0, "closed": 0}
    accounts = ensure_bots(settings, database)
    if only_timeframe is not None:
        accounts = [account for account in accounts if account.timeframe == only_timeframe]
    if exclude_timeframe is not None:
        accounts = [account for account in accounts if account.timeframe != exclude_timeframe]
    if not any(account.enabled for account in accounts):
        with database.session() as session:
            open_positions = session.scalar(
                select(func.count())
                .select_from(BotPosition)
                .where(
                    BotPosition.status == "open",
                    BotPosition.account_id.in_([account.id for account in accounts]),
                )
            )
        if not open_positions:
            return {"accounts": len(accounts), "opened": 0, "closed": 0}
    opened = 0
    closed_before = 0
    microstructure: dict[str, dict[str, Any]] = {}
    if streaming is not None and hasattr(streaming, "microstructure"):
        for symbol in settings.streaming.symbols:
            microstructure[symbol] = streaming.microstructure(symbol)
    with database.session() as session:
        snapshots: dict[str, dict[str, Any]] = {}
        for account in accounts:
            account = session.get(BotAccount, account.id)
            if account is None:
                continue
            before = len(_positions(session, account.id))
            _check_exits(session, settings, feed, account)
            after = len(_positions(session, account.id))
            closed_before += before - after
            if account.enabled:
                state = _account_state(session, settings, feed, account)
                open_symbols = {p.symbol for p in state["positions"]}
                cooldown = (
                    timedelta(seconds=30)
                    if account.timeframe == "1s"
                    else timedelta(minutes=settings.bots.cooldown_minutes)
                )
                cooldown_start = datetime.now(UTC) - cooldown
                recent_closed = set(
                    session.scalars(
                        select(BotPosition.symbol).where(
                            BotPosition.account_id == account.id,
                            BotPosition.status == "closed",
                            BotPosition.exit_time >= cooldown_start,
                        )
                    ).all()
                )
                if account.timeframe == "1s":
                    candidates = tick_scalper_signals(feed, settings, microstructure=microstructure)
                else:
                    if account.timeframe not in snapshots:
                        snapshots[account.timeframe] = intelligence_snapshot(
                            session,
                            settings,
                            database,
                            timeframe=account.timeframe,
                            microstructure=microstructure,
                        )
                    candidates = strategy_signals(
                        account.strategy, snapshots[account.timeframe], settings
                    )
                account.last_scan_at = datetime.now(UTC)
                account.last_signal_count = len(candidates)
                # Opposite signal exits
                for position in list(state["positions"]):
                    candidate = next(
                        (item for item in candidates if item["symbol"] == position.symbol),
                        None,
                    )
                    if (
                        candidate is not None
                        and candidate["side"] != position.side
                        and candidate["confidence"] >= 0.25
                    ):
                        _close_position(
                            session,
                            settings,
                            feed,
                            position,
                            reason="opposite_signal",
                        )
                        open_symbols.discard(position.symbol)
                entry_key = (
                    datetime.now(UTC).strftime("%Y%m%d%H%M%S")
                    if account.timeframe == "1s"
                    else datetime.now(UTC).strftime("%Y%m%d%H%M")
                )
                if account.last_entry_minute != entry_key:
                    opened_here = 0
                    entry_limit = (
                        1 if account.timeframe == "1s" else settings.bots.max_new_per_cycle
                    )
                    for candidate in candidates:
                        if opened_here >= entry_limit:
                            break
                        if account.timeframe == "1s" and len(open_symbols) >= TICK_MAX_POSITIONS:
                            break
                        if (
                            candidate["symbol"] in open_symbols
                            or candidate["symbol"] in recent_closed
                        ):
                            continue
                        position = _open_position(session, settings, feed, account, candidate)
                        if position is not None:
                            open_symbols.add(position.symbol)
                            opened += 1
                            opened_here += 1
                    if opened_here:
                        account.last_entry_minute = entry_key
            _snapshot(session, settings, feed, account)
    return {"accounts": len(accounts), "opened": opened, "closed": closed_before}


def _trade_stats(session: Session, account_id: int) -> dict[str, Any]:
    closed = list(
        session.scalars(
            select(BotPosition).where(
                BotPosition.account_id == account_id,
                BotPosition.status == "closed",
            )
        ).all()
    )
    wins = [trade for trade in closed if trade.realized_pnl > 0]
    losses = [trade for trade in closed if trade.realized_pnl < 0]
    gross_profit = sum(trade.realized_pnl for trade in wins)
    gross_loss = -sum(trade.realized_pnl for trade in losses)
    return {
        "trades": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(closed) * 100 if closed else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "average_win": gross_profit / len(wins) if wins else 0.0,
        "average_loss": -gross_loss / len(losses) if losses else 0.0,
    }


def _bot_detail(
    session: Session, settings: Settings, feed: FuturesMarkFeed | None, account: BotAccount
) -> dict[str, Any]:
    state = _account_state(session, settings, feed, account)
    stats = _trade_stats(session, account.id)
    today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    today_realized = session.scalar(
        select(func.coalesce(func.sum(BotPosition.realized_pnl), 0.0)).where(
            BotPosition.account_id == account.id,
            BotPosition.status == "closed",
            BotPosition.exit_time >= today_start,
        )
    )
    today_trades = session.scalar(
        select(func.count())
        .select_from(BotPosition)
        .where(
            BotPosition.account_id == account.id,
            BotPosition.status == "closed",
            BotPosition.exit_time >= today_start,
        )
    )
    ev_since = datetime.now(UTC) - timedelta(minutes=1)
    ev_accepted = session.scalar(
        select(func.count())
        .select_from(EvDecision)
        .where(
            EvDecision.account_id == account.id,
            EvDecision.accepted.is_(True),
            EvDecision.created_at >= ev_since,
        )
    )
    ev_rejected = session.scalar(
        select(func.count())
        .select_from(EvDecision)
        .where(
            EvDecision.account_id == account.id,
            EvDecision.accepted.is_(False),
            EvDecision.created_at >= ev_since,
        )
    )
    total_positions = session.scalar(
        select(func.count()).select_from(BotPosition).where(BotPosition.account_id == account.id)
    )
    maker_entries = session.scalar(
        select(func.count())
        .select_from(BotPosition)
        .where(
            BotPosition.account_id == account.id,
            BotPosition.entry_mode == "maker",
        )
    )
    maker_tp = session.scalar(
        select(func.count())
        .select_from(BotPosition)
        .where(
            BotPosition.account_id == account.id,
            BotPosition.exit_mode == "maker",
        )
    )
    market_rows = queries.futures_market_rows(
        session,
        settings,
        timeframe="1m" if account.timeframe == "1s" else account.timeframe,
    )
    best_row = max(
        (row for row in market_rows if row.get("technical_score") is not None),
        key=lambda row: float(row["technical_score"]),
        default=None,
    )
    params = STRATEGIES[normalize_strategy_key(account.strategy)]
    is_tick = account.timeframe == "1s"
    round_trip_cost_pct = (
        settings.futures.taker_fee_pct * 2.0 + settings.futures.slippage_bps / 100.0 * 2.0
    )
    if is_tick:
        stop_pct = 0.3
        tp_pct = 0.5
    else:
        stop_pct = (params.min_stop_pct + params.max_stop_pct) / 2.0 * 100.0
        tp_pct = stop_pct * params.tp_multiple
    break_even_win_rate = (
        (stop_pct + round_trip_cost_pct) / (tp_pct + stop_pct) * 100.0
        if tp_pct + stop_pct > 0
        else 0.0
    )
    if is_tick:
        entry_rule = "1s tick momentum: enter with the last 5–12 mark move (≥0.02%)."
        stop_rule = "0.30% fixed stop"
        take_profit_rule = "0.50% fixed take-profit"
        max_hold = "5 minutes"
        scan_rule = "every 1 second"
    else:
        entry_rules = {
            "momentum": (
                f"Momentum: {account.timeframe} technical score ≥ "
                f"{params.min_technical_long:.2f}, trend not bearish, composite ≥ "
                f"{params.entry_threshold:.2f}."
            ),
            "sentiment": (
                f"Event & sentiment: {account.timeframe} technical ≥ "
                f"{params.min_technical_long:.2f} plus news/AI/derivatives boost; "
                f"score ≥ {params.entry_threshold:.2f}."
            ),
            "ensemble": (
                f"Ensemble: {account.timeframe} technical ≥ "
                f"{params.min_technical_long:.2f}, P(long) ≥ "
                f"{params.min_probability_long:.2f} or P(short) ≥ "
                f"{params.min_probability_short:.2f}, model/technical alignment."
            ),
        }
        entry_rule = entry_rules.get(normalize_strategy_key(account.strategy), "Strategy filters")
        stop_rule = (
            f"{params.stop_atr_multiple:.1f}× ATR clamped "
            f"{params.min_stop_pct * 100:.1f}–{params.max_stop_pct * 100:.1f}%"
        )
        take_profit_rule = f"{params.tp_multiple:.1f}R"
        max_hold = (
            f"{TIMEFRAME_HOLD_MINUTES.get(account.timeframe, params.time_stop_minutes)} minutes"
        )
        scan_rule = "every 5 seconds"
    snapshots = list(
        session.scalars(
            select(BotSnapshot)
            .where(BotSnapshot.account_id == account.id)
            .order_by(BotSnapshot.created_at.desc())
            .limit(300)
        ).all()
    )
    peak = 0.0
    max_drawdown = 0.0
    curve = []
    for snapshot in reversed(snapshots):
        peak = max(peak, snapshot.equity)
        drawdown = (snapshot.equity / peak - 1) * 100 if peak > 0 else 0
        max_drawdown = min(max_drawdown, drawdown)
        curve.append(
            {
                "time": snapshot.created_at.isoformat(),
                "equity": snapshot.equity,
                "drawdown": drawdown,
            }
        )
    decisions = session.scalars(
        select(BotDecision)
        .where(BotDecision.account_id == account.id)
        .order_by(BotDecision.created_at.desc())
        .limit(30)
    ).all()
    return {
        "key": account.key,
        "name": account.name,
        "strategy": account.strategy,
        "model_version": account.model_version,
        "enabled": account.enabled,
        "timeframe": account.timeframe,
        "plan": {
            "entry": entry_rule,
            "stop": stop_rule,
            "take_profit": take_profit_rule,
            "max_hold": max_hold,
            "scan": scan_rule,
            "risk_pct": 0.05 if is_tick else settings.bots.risk_per_trade_pct,
            "leverage": min(settings.bots.default_leverage, settings.bots.max_leverage),
            "ev_gate": (
                f"TP >= {settings.ev_gate.min_tp_cost_multiple:.0f}x cost; "
                + (
                    "positive net edge required"
                    if account.timeframe in settings.ev_gate.require_probability_edge_timeframes
                    else "net edge monitored"
                )
            ),
            "execution": settings.bots.execution_mode,
        },
        "last_scan_at": account.last_scan_at.isoformat() if account.last_scan_at else None,
        "last_signal_count": account.last_signal_count,
        "best_technical": (
            {
                "symbol": best_row["symbol"],
                "score": round(float(best_row["technical_score"]), 4),
                "required": params.min_technical_long,
                "entry_threshold": params.entry_threshold,
            }
            if best_row is not None
            else None
        ),
        "required_probability_long": params.min_probability_long,
        "starting_balance": account.starting_balance,
        "equity": state["equity"],
        "cash": state["cash"],
        "available_margin": state["available_margin"],
        "margin_used": state["margin_used"],
        "unrealized_pnl": state["unrealized_pnl"],
        "realized_pnl": state["realized_pnl"],
        "fees_paid": state["fees_paid"],
        "funding_paid": state["funding_paid"],
        "net_profit": state["equity"] - account.starting_balance,
        "return_pct": (
            (state["equity"] / account.starting_balance - 1) * 100
            if account.starting_balance > 0
            else 0
        ),
        "max_drawdown_pct": max_drawdown,
        "today_pnl": float(today_realized or 0.0),
        "today_trades": int(today_trades or 0),
        "average_fee": (account.fees_paid / stats["trades"]) if stats["trades"] else 0.0,
        "break_even_win_rate": break_even_win_rate,
        "ev_accepted": int(ev_accepted or 0),
        "ev_rejected": int(ev_rejected or 0),
        "maker_fill_rate": (maker_entries / total_positions * 100.0) if total_positions else 0.0,
        "maker_tp_rate": (maker_tp / total_positions * 100.0) if total_positions else 0.0,
        **stats,
        "open_positions": [
            {
                "id": position.id,
                "bracket_id": position.bracket_id,
                "entry_mode": position.entry_mode,
                "exit_mode": position.exit_mode,
                "symbol": position.symbol,
                "side": position.side,
                "quantity": position.quantity,
                "entry_price": position.entry_price,
                "mark_price": state["prices"].get(position.symbol, position.entry_price),
                "margin": position.margin,
                "leverage": position.leverage,
                "stop_price": position.stop_price,
                "take_profit_price": position.take_profit_price,
                "liquidation_price": position.liquidation_price,
                "unrealized_pnl": (
                    state["prices"].get(position.symbol, position.entry_price)
                    - position.entry_price
                )
                * position.quantity
                * (1 if position.side == "long" else -1),
                "entry_time": position.entry_time.isoformat(),
                "time_stop_at": position.time_stop_at.isoformat(),
                "confidence": position.entry_confidence,
                "exit_reason": position.exit_reason,
                "funding_paid": position.funding_paid,
                "ev_net_edge_pct": position.ev_net_edge_pct,
                "ev_cost_pct": position.ev_cost_pct,
                "ev_tp_cost_multiple": position.ev_tp_cost_multiple,
                "ev_reason": position.ev_reason,
                "reason": position.reason,
            }
            for position in state["positions"]
        ],
        "decisions": [
            {
                "symbol": item.symbol,
                "action": item.action,
                "confidence": item.confidence,
                "reason": item.reason,
                "created_at": item.created_at.isoformat(),
            }
            for item in decisions
        ],
        "equity_curve": curve,
    }


def bot_summaries(
    settings: Settings,
    database: Database,
    feed: FuturesMarkFeed | None,
) -> list[dict[str, Any]]:
    ensure_bots(settings, database)
    with database.session() as session:
        accounts = list(session.scalars(select(BotAccount).order_by(BotAccount.id)).all())
        return [_bot_detail(session, settings, feed, account) for account in accounts]


def bot_detail(
    settings: Settings,
    database: Database,
    feed: FuturesMarkFeed | None,
    key: str,
) -> dict[str, Any] | None:
    ensure_bots(settings, database)
    with database.session() as session:
        account = session.scalar(select(BotAccount).where(BotAccount.key == key))
        if account is None:
            return None
        return _bot_detail(session, settings, feed, account)


def bot_trades(
    settings: Settings,
    database: Database,
    *,
    key: str | None = None,
    symbol: str | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    ensure_bots(settings, database)
    conditions = [BotPosition.status == "closed"]
    if key:
        conditions.append(BotAccount.key == key)
    if symbol:
        conditions.append(BotPosition.symbol == symbol.upper())
    limit = max(1, min(1000, int(limit)))
    with database.session() as session:
        rows = session.execute(
            select(BotPosition, BotAccount)
            .join(BotAccount, BotAccount.id == BotPosition.account_id)
            .where(*conditions)
            .order_by(BotPosition.exit_time.desc())
            .limit(limit)
        ).all()
    trades = []
    for position, account in rows:
        pnl = float(position.realized_pnl)
        trades.append(
            {
                "account_key": account.key,
                "account_name": account.name,
                "bracket_id": position.bracket_id,
                "entry_mode": position.entry_mode,
                "exit_mode": position.exit_mode,
                "symbol": position.symbol,
                "side": position.side,
                "entry_time": position.entry_time.isoformat() if position.entry_time else None,
                "exit_time": position.exit_time.isoformat() if position.exit_time else None,
                "entry_price": position.entry_price,
                "exit_price": position.exit_price,
                "quantity": position.quantity,
                "notional": position.notional,
                "margin": position.margin,
                "leverage": position.leverage,
                "stop_price": position.stop_price,
                "take_profit_price": position.take_profit_price,
                "pnl": pnl,
                "return_pct": (pnl / position.margin * 100.0) if position.margin > 0 else 0.0,
                "fees": position.fees_paid,
                "funding": position.funding_paid,
                "exit_reason": position.exit_reason,
                "confidence": position.entry_confidence,
                "ev_net_edge_pct": position.ev_net_edge_pct,
                "ev_cost_pct": position.ev_cost_pct,
                "ev_tp_cost_multiple": position.ev_tp_cost_multiple,
                "ev_reason": position.ev_reason,
                "reason": position.reason,
            }
        )
    return {"as_of": datetime.now(UTC).isoformat(), "count": len(trades), "trades": trades}


def set_bot_enabled(
    settings: Settings,
    database: Database,
    key: str,
    enabled: bool,
) -> dict[str, Any] | None:
    ensure_bots(settings, database)
    with database.session() as session:
        account = session.scalar(select(BotAccount).where(BotAccount.key == key))
        if account is None:
            return None
        account.enabled = enabled
        session.flush()
        return {
            "key": account.key,
            "name": account.name,
            "enabled": account.enabled,
        }


def set_bot_timeframe(
    settings: Settings,
    database: Database,
    key: str,
    timeframe: str,
) -> dict[str, Any] | None:
    if timeframe not in BOT_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    ensure_bots(settings, database)
    with database.session() as session:
        account = session.scalar(select(BotAccount).where(BotAccount.key == key))
        if account is None:
            return None
        account.timeframe = timeframe
        account.last_entry_minute = ""
        session.flush()
        return {
            "key": account.key,
            "name": account.name,
            "timeframe": account.timeframe,
            "enabled": account.enabled,
        }
