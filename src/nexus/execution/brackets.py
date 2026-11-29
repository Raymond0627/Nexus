"""Bracket construction, liquidation guard, and break-even helpers."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from nexus.execution.futures_paper import _liquidation_price
from nexus.storage.models import BotPosition, FuturesPosition


class BracketError(ValueError):
    """Raised when a bracket cannot be constructed safely."""


@dataclass(frozen=True)
class BracketPreset:
    name: str
    tp_pct: float | None
    stop_pct: float | None
    max_hold_seconds: int | None
    use_atr: bool = False


@dataclass(frozen=True)
class BracketSpec:
    bracket_id: str
    preset: str
    side: str
    entry_price: float
    stop_price: float
    take_profit_price: float
    stop_pct: float
    tp_pct: float
    max_hold_seconds: int


PRESETS: dict[str, BracketPreset] = {
    "scalp_05": BracketPreset(
        name="scalp_05",
        tp_pct=0.5,
        stop_pct=0.3,
        max_hold_seconds=300,
    ),
    "scalp_03": BracketPreset(
        name="scalp_03",
        tp_pct=0.3,
        stop_pct=0.2,
        max_hold_seconds=120,
    ),
    "volatility_scaled": BracketPreset(
        name="volatility_scaled",
        tp_pct=None,
        stop_pct=None,
        max_hold_seconds=None,
        use_atr=True,
    ),
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def resolve_bracket(
    *,
    side: str,
    entry_price: float,
    preset: str,
    atr_pct: float,
    tp_multiple: float = 1.0,
    stop_atr_multiple: float = 8.0,
    min_stop_pct: float = 2.0,
    max_stop_pct: float = 3.0,
    max_hold_seconds: int | None = None,
) -> BracketSpec:
    if side not in {"long", "short"}:
        raise BracketError("Bracket side must be long or short")
    if entry_price <= 0:
        raise BracketError("Bracket entry price must be positive")
    definition = PRESETS.get(preset)
    if definition is None:
        raise BracketError(f"Unknown bracket preset: {preset}")
    if definition.use_atr:
        stop_pct = _clamp(float(atr_pct) * stop_atr_multiple, min_stop_pct, max_stop_pct)
        tp_pct = stop_pct * max(0.1, tp_multiple)
        hold_seconds = max_hold_seconds or 1800
    else:
        stop_pct = float(definition.stop_pct or 0.0)
        tp_pct = float(definition.tp_pct or 0.0)
        hold_seconds = max_hold_seconds or definition.max_hold_seconds or 1800
    if stop_pct <= 0 or tp_pct <= 0:
        raise BracketError("Bracket stop and take-profit must be positive")
    if side == "long":
        stop_price = entry_price * (1.0 - stop_pct / 100.0)
        take_profit_price = entry_price * (1.0 + tp_pct / 100.0)
    else:
        stop_price = entry_price * (1.0 + stop_pct / 100.0)
        take_profit_price = entry_price * (1.0 - tp_pct / 100.0)
    return BracketSpec(
        bracket_id=uuid.uuid4().hex,
        preset=definition.name,
        side=side,
        entry_price=entry_price,
        stop_price=stop_price,
        take_profit_price=take_profit_price,
        stop_pct=stop_pct,
        tp_pct=tp_pct,
        max_hold_seconds=int(hold_seconds),
    )


def validate_liquidation_guard(
    spec: BracketSpec,
    *,
    leverage: float,
    maintenance_margin_pct: float,
    max_fraction: float = 0.3,
) -> None:
    liquidation = _liquidation_price(
        spec.side,
        spec.entry_price,
        leverage,
        maintenance_margin_pct,
    )
    stop_distance = abs(spec.entry_price - spec.stop_price)
    liquidation_distance = abs(spec.entry_price - liquidation)
    if liquidation_distance <= 0:
        raise BracketError("Invalid liquidation distance")
    if stop_distance > liquidation_distance * max_fraction:
        raise BracketError(
            f"Stop is {stop_distance / liquidation_distance:.1%} of the liquidation "
            f"distance; allowed {max_fraction:.0%}"
        )


def break_even_price(
    side: str,
    entry_price: float,
    cost_pct: float,
) -> float:
    buffer = max(0.0, float(cost_pct)) / 100.0
    return entry_price * (1.0 + buffer) if side == "long" else entry_price * (1.0 - buffer)


def unlock_break_even(
    side: str,
    entry_price: float,
    take_profit_price: float,
    current_price: float,
    ratio: float,
) -> bool:
    """Return True when price has travelled ``ratio`` of the way to target."""
    ratio = max(0.0, min(1.0, float(ratio)))
    if side == "long":
        trigger = entry_price + (take_profit_price - entry_price) * ratio
        return current_price >= trigger
    trigger = entry_price - (entry_price - take_profit_price) * ratio
    return current_price <= trigger


def unprotected_counts(session: Session) -> dict[str, int]:
    """Count open positions missing a stop or take-profit."""
    bot_count = session.scalar(
        select(func.count())
        .select_from(BotPosition)
        .where(
            BotPosition.status == "open",
            or_(BotPosition.stop_price <= 0, BotPosition.take_profit_price <= 0),
        )
    )
    futures_count = session.scalar(
        select(func.count())
        .select_from(FuturesPosition)
        .where(
            FuturesPosition.status == "open",
            or_(
                FuturesPosition.stop_price.is_(None),
                FuturesPosition.stop_price <= 0,
                FuturesPosition.take_profit_price.is_(None),
                FuturesPosition.take_profit_price <= 0,
            ),
        )
    )
    return {"bots": int(bot_count or 0), "futures": int(futures_count or 0)}
