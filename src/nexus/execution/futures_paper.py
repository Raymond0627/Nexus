"""Paper perpetual-futures ledger: leverage, shorts, funding, and liquidation.

No exchange order endpoint is used. Fills are simulated from public mark prices,
with configured fees and slippage.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.adapters.derivatives.marks import FuturesMarkFeed, FuturesQuote
from nexus.core.settings import Settings
from nexus.storage.models import (
    FuturesAccount,
    FuturesFill,
    FuturesOrder,
    FuturesPortfolioSnapshot,
    FuturesPosition,
)
from nexus.storage.repositories import (
    get_asset,
    latest_derivatives,
    latest_snapshots,
)

logger = logging.getLogger(__name__)

EIGHT_HOURS = 8 * 60 * 60


class FuturesPaperError(RuntimeError):
    """Raised when a paper futures action violates a rule."""


def _account(session: Session, settings: Settings) -> FuturesAccount:
    account = session.get(FuturesAccount, 1)
    if account is None:
        account = FuturesAccount(
            id=1,
            cash=settings.futures.starting_balance,
            starting_balance=settings.futures.starting_balance,
        )
        session.add(account)
        session.flush()
    return account


def _open_positions(session: Session) -> list[FuturesPosition]:
    return list(
        session.scalars(
            select(FuturesPosition)
            .where(FuturesPosition.status == "open")
            .order_by(FuturesPosition.entry_time.desc())
        ).all()
    )


def _market_data(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    symbols: set[str],
) -> tuple[dict[str, float], dict[str, FuturesQuote], dict[str, float]]:
    quotes = feed.quotes() if feed is not None else {}
    spot = latest_snapshots(session)
    derivatives = latest_derivatives(session)
    prices: dict[str, float] = {}
    funding: dict[str, float] = {}
    for symbol in symbols:
        quote = quotes.get(symbol)
        if quote is not None and quote.mark_price > 0:
            prices[symbol] = quote.mark_price
            funding[symbol] = quote.funding_rate
            continue
        snapshot = spot.get(symbol)
        if snapshot is not None and snapshot.last_price > 0:
            prices[symbol] = float(snapshot.last_price)
        metric = derivatives.get(symbol)
        if metric is not None:
            funding[symbol] = float(metric.funding_rate)
    return prices, quotes, funding


def _mark_price(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    symbol: str,
) -> tuple[float, float]:
    prices, quotes, funding = _market_data(session, settings, feed, {symbol})
    if quotes:
        quote = quotes.get(symbol)
        if quote is None or quote.mark_price <= 0:
            raise FuturesPaperError(f"No futures mark price available for {symbol}")
        return quote.mark_price, quote.funding_rate
    price = prices.get(symbol)
    if price is None or price <= 0:
        raise FuturesPaperError(f"No mark price available for {symbol}")
    return price, funding.get(symbol, 0.0)


def _liquidation_price(
    side: str,
    entry: float,
    leverage: float,
    maintenance_pct: float,
) -> float:
    buffer = maintenance_pct / 100.0
    if side == "long":
        price = entry * (1.0 - 1.0 / leverage + buffer)
    else:
        price = entry * (1.0 + 1.0 / leverage - buffer)
    return max(price, entry * 0.01)


def _funding_periods(entry_time: datetime, now: datetime) -> int:
    if entry_time.tzinfo is None:
        entry_time = entry_time.replace(tzinfo=UTC)
    return max(0, int((now - entry_time).total_seconds() // EIGHT_HOURS))


def _funding_cost(
    position: FuturesPosition,
    rate: float,
    now: datetime,
) -> float:
    periods = _funding_periods(position.entry_time, now)
    if periods <= 0:
        return 0.0
    side = 1.0 if position.side == "long" else -1.0
    return rate * position.notional * periods * side


def _position_pnl(position: FuturesPosition, price: float) -> float:
    direction = 1.0 if position.side == "long" else -1.0
    return (price - position.entry_price) * position.quantity * direction


def _snapshot(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    account: FuturesAccount,
    *,
    persist: bool = True,
) -> dict[str, Any]:
    positions = _open_positions(session)
    prices, quotes, funding = _market_data(
        session, settings, feed, {position.symbol for position in positions}
    )
    unrealized = 0.0
    margin_used = 0.0
    for position in positions:
        price = prices.get(position.symbol, position.entry_price)
        unrealized += _position_pnl(position, price)
        margin_used += position.margin

    equity = account.cash + unrealized
    today = datetime.now(UTC).date().isoformat()
    if account.day_date != today or account.day_start_equity <= 0:
        account.day_date = today
        account.day_start_equity = equity
    daily_pnl_pct = (
        (equity / account.day_start_equity - 1.0) * 100.0 if account.day_start_equity > 0 else 0.0
    )
    available = account.cash - margin_used

    if persist:
        session.add(
            FuturesPortfolioSnapshot(
                cash=account.cash,
                equity=equity,
                margin_used=margin_used,
                realized_pnl=account.realized_pnl,
                unrealized_pnl=unrealized,
                open_positions=len(positions),
            )
        )
    return {
        "cash": account.cash,
        "equity": equity,
        "available_margin": available,
        "margin_used": margin_used,
        "unrealized_pnl": unrealized,
        "realized_pnl": account.realized_pnl,
        "fees_paid": account.fees_paid,
        "funding_paid": account.funding_paid,
        "daily_pnl_pct": daily_pnl_pct,
        "day_start_equity": account.day_start_equity,
        "open_positions": float(len(positions)),
        "prices": prices,
        "quotes": quotes,
        "funding": funding,
    }


def _risk_state(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
) -> tuple[dict[str, Any], list[FuturesPosition]]:
    account = _account(session, settings)
    state = _snapshot(session, settings, feed, account, persist=False)
    return state, _open_positions(session)


def _check_risk(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    *,
    margin: float,
    symbol: str,
    notional: float = 0.0,
) -> dict[str, Any]:
    state, positions = _risk_state(session, settings, feed)
    kill_file = settings.resolve_path(settings.futures.kill_switch_file)
    if kill_file.exists():
        raise FuturesPaperError(f"Kill switch active ({kill_file})")
    if len(positions) >= settings.futures.max_positions:
        raise FuturesPaperError("Maximum open futures positions reached")
    if any(position.symbol == symbol for position in positions):
        raise FuturesPaperError("A futures position is already open for this asset")
    equity = float(state["equity"])
    max_total_margin = equity * settings.futures.max_total_margin_pct / 100.0
    if float(state["margin_used"]) + margin > max_total_margin:
        raise FuturesPaperError("Maximum total futures margin reached")
    if float(state["available_margin"]) < margin:
        raise FuturesPaperError("Insufficient available futures margin")
    current_notional = sum(position.notional for position in positions)
    max_notional = equity * settings.futures.max_notional_pct / 100.0
    if notional > 0 and current_notional + notional > max_notional:
        raise FuturesPaperError("Maximum futures notional exposure reached")
    if float(state["day_start_equity"]) > 0:
        loss = (float(state["day_start_equity"]) - equity) / float(state["day_start_equity"])
        if loss >= settings.futures.daily_loss_limit_pct / 100.0:
            raise FuturesPaperError(f"Daily loss limit hit ({loss:.2%})")
    return state


def risk_checks(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
) -> tuple[list[dict[str, str]], dict[str, Any], list[FuturesPosition]]:
    state, positions = _risk_state(session, settings, feed)
    kill_file = settings.resolve_path(settings.futures.kill_switch_file)
    equity = float(state["equity"])
    margin_pct = float(state["margin_used"]) / equity * 100.0 if equity > 0 else 0.0
    daily_loss = -float(state["daily_pnl_pct"])
    checks: list[dict[str, str]] = []

    checks.append(
        {
            "key": "kill_switch",
            "label": "Kill switch",
            "status": "blocked" if kill_file.exists() else "ok",
            "detail": "Active" if kill_file.exists() else "Inactive",
        }
    )
    checks.append(
        {
            "key": "daily_loss",
            "label": "Daily loss",
            "status": (
                "blocked"
                if daily_loss >= settings.futures.daily_loss_limit_pct
                else "warn"
                if daily_loss >= settings.futures.daily_loss_limit_pct * 0.75
                else "ok"
            ),
            "detail": (f"{daily_loss:.2f}% used of {settings.futures.daily_loss_limit_pct:.2f}%"),
        }
    )
    checks.append(
        {
            "key": "position_slots",
            "label": "Position slots",
            "status": ("blocked" if len(positions) >= settings.futures.max_positions else "ok"),
            "detail": f"{len(positions)} of {settings.futures.max_positions} used",
        }
    )
    checks.append(
        {
            "key": "margin",
            "label": "Margin used",
            "status": (
                "blocked"
                if margin_pct >= settings.futures.max_total_margin_pct
                else "warn"
                if margin_pct >= settings.futures.max_total_margin_pct * 0.8
                else "ok"
            ),
            "detail": (f"{margin_pct:.1f}% of {settings.futures.max_total_margin_pct:.1f}%"),
        }
    )
    checks.append(
        {
            "key": "available_margin",
            "label": "Available margin",
            "status": "ok" if state["available_margin"] > 0 else "blocked",
            "detail": f"${state['available_margin']:,.2f} free",
        }
    )
    notional_used = sum(position.notional for position in positions)
    notional_pct = notional_used / equity * 100.0 if equity > 0 else 0.0
    checks.append(
        {
            "key": "notional",
            "label": "Notional exposure",
            "status": (
                "blocked"
                if notional_pct >= settings.futures.max_notional_pct
                else "warn"
                if notional_pct >= settings.futures.max_notional_pct * 0.8
                else "ok"
            ),
            "detail": (f"{notional_pct:.1f}% of {settings.futures.max_notional_pct:.1f}%"),
        }
    )
    return checks, state, positions


def _position_view(
    position: FuturesPosition,
    price: float,
    quote: FuturesQuote | None,
    funding_rate: float,
    settings: Settings,
) -> dict[str, Any]:
    pnl = _position_pnl(position, price)
    funding = _funding_cost(position, funding_rate, datetime.now(UTC))
    maintenance = position.notional * settings.futures.maintenance_margin_pct / 100.0
    margin_balance = max(0.001, position.margin + pnl)
    roe = pnl / position.margin * 100.0 if position.margin > 0 else 0.0
    return {
        "id": position.id,
        "symbol": position.symbol,
        "side": position.side,
        "quantity": position.quantity,
        "entry_price": position.entry_price,
        "mark_price": price,
        "notional": position.notional,
        "margin": position.margin,
        "leverage": position.leverage,
        "liquidation_price": position.liquidation_price,
        "stop_price": position.stop_price,
        "take_profit_price": position.take_profit_price,
        "unrealized_pnl": pnl,
        "roe_pct": roe,
        "maintenance_margin": maintenance,
        "margin_ratio_pct": maintenance / margin_balance * 100.0,
        "funding_accrued": funding,
        "liquidation_distance_pct": (
            abs(price - position.liquidation_price) / price * 100.0 if price > 0 else 0.0
        ),
        "mark_updated_at": quote.updated_at.isoformat() if quote else None,
        "entry_time": position.entry_time.isoformat()
        if hasattr(position.entry_time, "isoformat")
        else str(position.entry_time),
    }


def account_state(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
) -> dict[str, Any]:
    account = _account(session, settings)
    state = _snapshot(session, settings, feed, account, persist=False)
    positions = _open_positions(session)
    orders = session.scalars(
        select(FuturesOrder).order_by(FuturesOrder.created_at.desc()).limit(50)
    ).all()
    snapshots = list(
        session.scalars(
            select(FuturesPortfolioSnapshot)
            .order_by(FuturesPortfolioSnapshot.created_at.desc())
            .limit(200)
        ).all()
    )
    curve: list[dict[str, Any]] = []
    peak = 0.0
    max_drawdown = 0.0
    for snapshot in reversed(snapshots):
        peak = max(peak, snapshot.equity)
        drawdown = (snapshot.equity / peak - 1.0) * 100.0 if peak > 0 else 0.0
        max_drawdown = min(max_drawdown, drawdown)
        curve.append(
            {
                "time": snapshot.created_at.isoformat()
                if hasattr(snapshot.created_at, "isoformat")
                else str(snapshot.created_at),
                "equity": snapshot.equity,
                "drawdown": drawdown,
            }
        )
    prices = state["prices"]
    return {
        "cash": state["cash"],
        "equity": state["equity"],
        "available_margin": state["available_margin"],
        "margin_used": state["margin_used"],
        "unrealized_pnl": state["unrealized_pnl"],
        "realized_pnl": state["realized_pnl"],
        "fees_paid": state["fees_paid"],
        "funding_paid": state["funding_paid"],
        "today_pnl_pct": state["daily_pnl_pct"],
        "max_drawdown_pct": max_drawdown,
        "open_positions": len(positions),
        "max_positions": settings.futures.max_positions,
        "starting_balance": settings.futures.starting_balance,
        "max_leverage": settings.futures.max_leverage,
        "default_leverage": settings.futures.default_leverage,
        "taker_fee_pct": settings.futures.taker_fee_pct,
        "daily_loss_limit_pct": settings.futures.daily_loss_limit_pct,
        "positions": [
            _position_view(
                position,
                prices.get(position.symbol, position.entry_price),
                state["quotes"].get(position.symbol),
                state["funding"].get(position.symbol, 0.0),
                settings,
            )
            for position in positions
        ],
        "orders": [
            {
                "id": order.id,
                "symbol": order.symbol,
                "side": order.side,
                "margin": order.margin,
                "leverage": order.leverage,
                "notional": order.notional,
                "status": order.status,
                "requested_price": order.requested_price,
                "fill_price": order.fill_price,
                "stop_price": order.stop_price,
                "take_profit_price": order.take_profit_price,
                "fee": order.fee,
                "created_at": order.created_at.isoformat()
                if hasattr(order.created_at, "isoformat")
                else str(order.created_at),
                "rejection_reason": order.rejection_reason,
            }
            for order in orders
        ],
        "equity_curve": curve,
    }


def create_order(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    *,
    symbol: str,
    side: str,
    margin: float,
    leverage: float,
    stop_price: float | None = None,
    take_profit_price: float | None = None,
    origin: str = "manual",
) -> FuturesOrder:
    symbol = symbol.upper().strip()
    side = side.lower().strip()
    if side not in {"long", "short"}:
        raise FuturesPaperError("Futures side must be long or short")
    if settings.futures.symbols and symbol not in settings.futures.symbols:
        raise FuturesPaperError("Symbol is not in the paper futures watchlist")
    if not settings.futures.symbols and get_asset(session, symbol) is None:
        raise FuturesPaperError("Unknown or inactive futures asset")
    if margin <= 0:
        raise FuturesPaperError("Margin must be positive")
    if leverage < 1 or leverage > settings.futures.max_leverage:
        raise FuturesPaperError(f"Leverage must be between 1 and {settings.futures.max_leverage:g}")
    if leverage > settings.futures.max_leverage:
        raise FuturesPaperError("Leverage cap exceeded")
    price, _funding = _mark_price(session, settings, feed, symbol)
    notional = margin * leverage
    fee = notional * settings.futures.taker_fee_pct / 100.0
    _check_risk(
        session,
        settings,
        feed,
        margin=margin,
        symbol=symbol,
        notional=notional,
    )
    if leverage >= 10 and stop_price is None:
        raise FuturesPaperError("A stop price is required at 10x leverage or higher")
    liquidation = _liquidation_price(side, price, leverage, settings.futures.maintenance_margin_pct)
    if stop_price is not None:
        if side == "long" and stop_price >= price:
            raise FuturesPaperError("Long stop must be below the mark price")
        if side == "short" and stop_price <= price:
            raise FuturesPaperError("Short stop must be above the mark price")
        if side == "long" and stop_price <= liquidation:
            raise FuturesPaperError("Long stop must be above the liquidation price")
        if side == "short" and stop_price >= liquidation:
            raise FuturesPaperError("Short stop must be below the liquidation price")
    if take_profit_price is not None:
        if side == "long" and take_profit_price <= price:
            raise FuturesPaperError("Long take-profit must be above the mark price")
        if side == "short" and take_profit_price >= price:
            raise FuturesPaperError("Short take-profit must be below the mark price")
    order = FuturesOrder(
        symbol=symbol,
        side=side,
        order_type="market",
        quantity=margin * leverage / price,
        margin=margin,
        leverage=leverage,
        notional=notional,
        requested_price=price,
        stop_price=stop_price,
        take_profit_price=take_profit_price,
        status="pending",
        origin=origin,
        fee=fee,
    )
    session.add(order)
    session.flush()
    logger.info(
        "Futures paper order %s pending: %s %s margin %.2f x%.2f",
        order.id,
        symbol,
        side,
        margin,
        leverage,
    )
    return order


def approve_order(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    order_id: int,
) -> FuturesPosition:
    order = session.get(FuturesOrder, order_id)
    if order is None or order.status != "pending":
        raise FuturesPaperError("Order is not pending approval")
    _check_risk(
        session,
        settings,
        feed,
        margin=order.margin,
        symbol=order.symbol,
        notional=order.notional,
    )
    mark, _funding = _mark_price(session, settings, feed, order.symbol)
    slippage = mark * settings.futures.slippage_bps / 10_000.0
    fill_price = mark + slippage if order.side == "long" else mark - slippage
    quantity = order.margin * order.leverage / fill_price
    notional = quantity * fill_price
    fee = notional * settings.futures.taker_fee_pct / 100.0
    account = _account(session, settings)
    state = _snapshot(session, settings, feed, account, persist=False)
    if float(state["available_margin"]) < order.margin + fee:
        order.status = "rejected"
        order.rejection_reason = "Insufficient margin at approval"
        order.decided_at = datetime.now(UTC)
        raise FuturesPaperError("Insufficient available margin at approval")

    account.cash -= fee
    account.realized_pnl -= fee
    account.fees_paid += fee
    order.status = "filled"
    order.decided_at = datetime.now(UTC)
    order.fill_price = fill_price
    order.quantity = quantity
    order.notional = notional
    order.fee = fee
    order.slippage_bps = settings.futures.slippage_bps
    session.add(
        FuturesFill(
            order_id=order.id,
            symbol=order.symbol,
            side="buy" if order.side == "long" else "sell",
            quantity=quantity,
            price=fill_price,
            fee=fee,
            slippage_bps=settings.futures.slippage_bps,
        )
    )
    liquidation = _liquidation_price(
        order.side,
        fill_price,
        order.leverage,
        settings.futures.maintenance_margin_pct,
    )
    position = FuturesPosition(
        symbol=order.symbol,
        side=order.side,
        quantity=quantity,
        entry_price=fill_price,
        notional=notional,
        margin=order.margin,
        leverage=order.leverage,
        stop_price=order.stop_price,
        take_profit_price=order.take_profit_price,
        liquidation_price=liquidation,
        status="open",
        fees_paid=fee,
    )
    session.add(position)
    session.flush()
    _snapshot(session, settings, feed, account)
    logger.info(
        "Futures order %s filled: %s %s %.6f",
        order.id,
        position.side,
        position.symbol,
        fill_price,
    )
    return position


def reject_order(session: Session, order_id: int, reason: str = "Rejected by user") -> None:
    order = session.get(FuturesOrder, order_id)
    if order is None or order.status != "pending":
        raise FuturesPaperError("Order is not pending approval")
    order.status = "rejected"
    order.rejection_reason = reason[:300]
    order.decided_at = datetime.now(UTC)


def close_position(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
    position_id: int,
    *,
    reason: str = "manual",
    exit_override: float | None = None,
) -> FuturesPosition:
    position = session.get(FuturesPosition, position_id)
    if position is None or position.status != "open":
        raise FuturesPaperError("Position is not open")
    mark, funding_rate = _mark_price(session, settings, feed, position.symbol)
    if exit_override is not None:
        exit_price = exit_override
    else:
        slippage = mark * settings.futures.slippage_bps / 10_000.0
        exit_price = mark - slippage if position.side == "long" else mark + slippage
    gross = _position_pnl(position, exit_price)
    exit_fee = position.quantity * exit_price * settings.futures.taker_fee_pct / 100.0
    funding = _funding_cost(position, funding_rate, datetime.now(UTC))
    net = gross - exit_fee - funding
    if reason == "liquidation":
        net = max(net, -position.margin)
    account = _account(session, settings)
    account.cash += net
    account.realized_pnl += net
    account.fees_paid += exit_fee
    account.funding_paid += funding
    position.status = "closed"
    position.exit_price = exit_price
    position.exit_time = datetime.now(UTC)
    position.fees_paid += exit_fee
    position.realized_pnl = gross - position.fees_paid - funding
    position.funding_paid = funding
    session.add(
        FuturesFill(
            order_id=None,
            symbol=position.symbol,
            side="sell" if position.side == "long" else "buy",
            quantity=position.quantity,
            price=exit_price,
            fee=exit_fee,
            slippage_bps=settings.futures.slippage_bps,
        )
    )
    session.flush()
    _snapshot(session, settings, feed, account)
    logger.info(
        "Futures position %s closed (%s): %.2f net P&L",
        position.id,
        reason,
        position.realized_pnl,
    )
    return position


def check_stops(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
) -> int:
    closed = 0
    for position in _open_positions(session):
        try:
            mark, _funding = _mark_price(session, settings, feed, position.symbol)
        except FuturesPaperError:
            continue
        liquidation = (
            mark <= position.liquidation_price
            if position.side == "long"
            else mark >= position.liquidation_price
        )
        if liquidation:
            close_position(
                session,
                settings,
                feed,
                position.id,
                reason="liquidation",
                exit_override=position.liquidation_price,
            )
            closed += 1
            continue
        if position.stop_price is not None:
            hit = (
                mark <= position.stop_price
                if position.side == "long"
                else mark >= position.stop_price
            )
            if hit:
                close_position(session, settings, feed, position.id, reason="stop")
                closed += 1
                continue
        if position.take_profit_price is not None:
            hit = (
                mark >= position.take_profit_price
                if position.side == "long"
                else mark <= position.take_profit_price
            )
            if hit:
                close_position(session, settings, feed, position.id, reason="take_profit")
                closed += 1
    return closed


def record_portfolio_snapshot(
    session: Session,
    settings: Settings,
    feed: FuturesMarkFeed | None,
) -> dict[str, Any]:
    account = _account(session, settings)
    state = _snapshot(session, settings, feed, account, persist=True)
    session.flush()
    return state
