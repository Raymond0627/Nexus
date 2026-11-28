"""Paper execution: pending approvals, simulated fills, positions, and ledger."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from nexus.core.settings import Settings
from nexus.storage.models import (
    PaperAccount,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PortfolioSnapshot,
)
from nexus.storage.repositories import latest_snapshots

logger = logging.getLogger(__name__)


class PaperError(RuntimeError):
    """Raised when a paper order or position violates a rule."""


def _account(session: Session, settings: Settings) -> PaperAccount:
    account = session.get(PaperAccount, 1)
    if account is None:
        account = PaperAccount(
            id=1,
            cash=settings.trading.starting_balance,
            starting_balance=settings.trading.starting_balance,
        )
        session.add(account)
        session.flush()
    return account


def _price(session: Session, symbol: str) -> float:
    snapshot = latest_snapshots(session).get(symbol)
    if snapshot is None or snapshot.last_price <= 0:
        raise PaperError(f"No usable market price for {symbol}")
    return float(snapshot.last_price)


def _open_positions(session: Session) -> list[PaperPosition]:
    return list(
        session.scalars(
            select(PaperPosition)
            .where(PaperPosition.status == "open")
            .order_by(PaperPosition.entry_time.desc())
        ).all()
    )


def _snapshot(session: Session, account: PaperAccount, *, persist: bool = True) -> dict[str, float]:
    positions = _open_positions(session)
    prices = latest_snapshots(session)
    market_value = 0.0
    exposure = 0.0
    unrealized = 0.0
    for position in positions:
        snapshot = prices.get(position.symbol)
        price = float(snapshot.last_price) if snapshot else position.entry_price
        market_value += position.quantity * price
        exposure += position.stake_amount
        unrealized += position.quantity * price - position.stake_amount

    equity = account.cash + market_value
    today = datetime.now(UTC).date().isoformat()
    if account.day_date != today or account.day_start_equity <= 0:
        account.day_date = today
        account.day_start_equity = equity
    daily_pnl_pct = (
        (equity / account.day_start_equity - 1.0) * 100.0 if account.day_start_equity > 0 else 0.0
    )

    if persist:
        session.add(
            PortfolioSnapshot(
                cash=account.cash,
                equity=equity,
                exposure=exposure,
                realized_pnl=account.realized_pnl,
                unrealized_pnl=unrealized,
                open_positions=len(positions),
            )
        )
    return {
        "cash": account.cash,
        "equity": equity,
        "exposure": exposure,
        "unrealized_pnl": unrealized,
        "realized_pnl": account.realized_pnl,
        "fees_paid": account.fees_paid,
        "daily_pnl_pct": daily_pnl_pct,
        "day_start_equity": account.day_start_equity,
        "open_positions": float(len(positions)),
    }


def account_snapshot(
    session: Session, settings: Settings
) -> tuple[dict[str, float], list[PaperPosition]]:
    """Return an unpersisted account valuation and its open positions."""
    account = _account(session, settings)
    return _snapshot(session, account, persist=False), _open_positions(session)


def record_portfolio_snapshot(session: Session, settings: Settings) -> dict[str, float]:
    """Persist a periodic equity point for the portfolio curve."""
    account = _account(session, settings)
    state = _snapshot(session, account, persist=True)
    session.flush()
    return state


def _check_risk(
    account: PaperAccount,
    equity: float,
    exposure: float,
    open_positions: int,
    stake: float,
    settings: Settings,
) -> None:
    kill_file = settings.resolve_path(settings.trading.kill_switch_file)
    if kill_file.exists():
        raise PaperError(f"Kill switch active ({kill_file})")
    if open_positions >= settings.trading.max_open_positions:
        raise PaperError("Maximum open positions reached")
    if account.cash < stake:
        raise PaperError("Insufficient paper cash")
    max_exposure = equity * settings.trading.max_total_exposure_pct / 100.0
    if exposure + stake > max_exposure:
        raise PaperError("Maximum paper exposure reached")
    if account.day_start_equity > 0:
        loss = (account.day_start_equity - equity) / account.day_start_equity
        if loss >= settings.trading.daily_loss_limit_pct / 100.0:
            raise PaperError(f"Daily loss limit hit ({loss:.2%})")


def create_order(
    session: Session,
    settings: Settings,
    *,
    symbol: str,
    stake: float,
    stop_price: float | None = None,
    origin: str = "manual",
) -> PaperOrder:
    symbol = symbol.upper().strip()
    if not symbol.endswith("/USDT"):
        raise PaperError("Only USDT spot pairs are supported")
    if stake <= 0:
        raise PaperError("Stake must be positive")
    if any(position.symbol == symbol for position in _open_positions(session)):
        raise PaperError("A position is already open for this asset")
    pending = session.scalar(
        select(PaperOrder).where(
            PaperOrder.symbol == symbol,
            PaperOrder.status == "pending",
        )
    )
    if pending is not None:
        raise PaperError("An order for this asset is already pending approval")
    price = _price(session, symbol)
    account = _account(session, settings)
    state = _snapshot(session, account, persist=False)
    _check_risk(
        account,
        state["equity"],
        state["exposure"],
        int(state["open_positions"]),
        stake,
        settings,
    )
    if stop_price is not None and stop_price >= price:
        raise PaperError("Stop price must be below the current price")
    order = PaperOrder(
        symbol=symbol,
        side="buy",
        quantity=stake / price,
        stake_amount=stake,
        requested_price=price,
        stop_price=stop_price,
        status="pending",
        origin=origin,
    )
    session.add(order)
    session.flush()
    logger.info("Paper order %s pending: %s %.2f USDT", order.id, symbol, stake)
    return order


def approve_order(
    session: Session,
    settings: Settings,
    order_id: int,
) -> PaperPosition:
    order = session.get(PaperOrder, order_id)
    if order is None or order.status != "pending":
        raise PaperError("Order is not pending approval")
    account = _account(session, settings)
    state = _snapshot(session, account, persist=False)
    _check_risk(
        account,
        state["equity"],
        state["exposure"],
        int(state["open_positions"]),
        order.stake_amount,
        settings,
    )
    if any(position.symbol == order.symbol for position in _open_positions(session)):
        raise PaperError("A position is already open for this asset")
    price = _price(session, order.symbol)
    slippage = price * settings.trading.slippage_bps / 10_000.0
    fill_price = price + slippage
    fee = order.stake_amount * settings.trading.fee_pct / 100.0
    total = order.stake_amount + fee
    if account.cash < total:
        order.status = "rejected"
        order.rejection_reason = "Insufficient cash at approval"
        order.decided_at = datetime.now(UTC)
        raise PaperError("Insufficient paper cash at approval")

    quantity = order.stake_amount / fill_price
    account.cash -= total
    account.fees_paid += fee
    order.status = "filled"
    order.decided_at = datetime.now(UTC)
    order.fill_price = fill_price
    order.fee = fee
    order.slippage_bps = settings.trading.slippage_bps
    order.quantity = quantity
    session.add(
        PaperFill(
            order_id=order.id,
            symbol=order.symbol,
            side="buy",
            quantity=quantity,
            price=fill_price,
            fee=fee,
            slippage_bps=settings.trading.slippage_bps,
        )
    )
    position = PaperPosition(
        symbol=order.symbol,
        quantity=quantity,
        entry_price=fill_price,
        stake_amount=order.stake_amount,
        stop_price=order.stop_price,
        status="open",
        fees_paid=fee,
    )
    session.add(position)
    session.flush()
    _snapshot(session, account)
    logger.info("Paper order %s filled at %.6f", order.id, fill_price)
    return position


def reject_order(session: Session, order_id: int, reason: str = "Rejected by user") -> None:
    order = session.get(PaperOrder, order_id)
    if order is None or order.status != "pending":
        raise PaperError("Order is not pending approval")
    order.status = "rejected"
    order.rejection_reason = reason[:300]
    order.decided_at = datetime.now(UTC)


def close_position(
    session: Session,
    settings: Settings,
    position_id: int,
    *,
    reason: str = "manual",
) -> PaperPosition:
    position = session.get(PaperPosition, position_id)
    if position is None or position.status != "open":
        raise PaperError("Position is not open")
    price = _price(session, position.symbol)
    slippage = price * settings.trading.slippage_bps / 10_000.0
    exit_price = price - slippage
    proceeds = position.quantity * exit_price
    fee = proceeds * settings.trading.fee_pct / 100.0
    net = proceeds - fee
    realized = net - position.stake_amount
    account = _account(session, settings)
    account.cash += net
    account.realized_pnl += realized
    account.fees_paid += fee
    position.status = "closed"
    position.exit_price = exit_price
    position.exit_time = datetime.now(UTC)
    position.realized_pnl = realized
    position.fees_paid += fee
    session.add(
        PaperFill(
            order_id=None,
            symbol=position.symbol,
            side="sell",
            quantity=position.quantity,
            price=exit_price,
            fee=fee,
            slippage_bps=settings.trading.slippage_bps,
        )
    )
    session.flush()
    _snapshot(session, account)
    logger.info("Paper position %s closed (%s): %.2f P&L", position.id, reason, realized)
    return position


def check_stops(session: Session, settings: Settings) -> int:
    stops = 0
    for position in _open_positions(session):
        if position.stop_price is None:
            continue
        snapshot = latest_snapshots(session).get(position.symbol)
        if snapshot is not None and snapshot.last_price <= position.stop_price:
            close_position(session, settings, position.id, reason="stop")
            stops += 1
    return stops


def account_state(session: Session, settings: Settings) -> dict[str, Any]:
    account = _account(session, settings)
    state = _snapshot(session, account, persist=False)
    positions = _open_positions(session)
    prices = latest_snapshots(session)
    orders = session.scalars(
        select(PaperOrder).order_by(PaperOrder.created_at.desc()).limit(50)
    ).all()
    snapshots = list(
        session.scalars(
            select(PortfolioSnapshot).order_by(PortfolioSnapshot.created_at.desc()).limit(200)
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
    return {
        "cash": state["cash"],
        "equity": state["equity"],
        "exposure": state["exposure"],
        "realized_pnl": state["realized_pnl"],
        "unrealized_pnl": state["unrealized_pnl"],
        "fees_paid": state["fees_paid"],
        "today_pnl_pct": state["daily_pnl_pct"],
        "max_drawdown_pct": max_drawdown,
        "open_positions": len(positions),
        "max_open_positions": settings.trading.max_open_positions,
        "starting_balance": settings.trading.starting_balance,
        "daily_loss_limit_pct": settings.trading.daily_loss_limit_pct,
        "max_total_exposure_pct": settings.trading.max_total_exposure_pct,
        "positions": [
            {
                "id": position.id,
                "symbol": position.symbol,
                "quantity": position.quantity,
                "entry_price": position.entry_price,
                "current_price": prices[position.symbol].last_price
                if position.symbol in prices
                else position.entry_price,
                "stake_amount": position.stake_amount,
                "stop_price": position.stop_price,
                "unrealized_pnl": position.quantity
                * (
                    prices[position.symbol].last_price
                    if position.symbol in prices
                    else position.entry_price
                )
                - position.stake_amount,
                "entry_time": position.entry_time.isoformat()
                if hasattr(position.entry_time, "isoformat")
                else str(position.entry_time),
            }
            for position in positions
        ],
        "orders": [
            {
                "id": order.id,
                "symbol": order.symbol,
                "side": order.side,
                "stake_amount": order.stake_amount,
                "status": order.status,
                "requested_price": order.requested_price,
                "fill_price": order.fill_price,
                "stop_price": order.stop_price,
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
