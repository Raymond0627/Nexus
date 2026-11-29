"""Shared microstructure features for live streaming and replay."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from nexus.core.settings import Settings


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if value is None:
        return None
    try:
        stamp = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _imbalance(buy: float, sell: float) -> float:
    total = buy + sell
    return (buy - sell) / total if total > 0 else 0.0


def compute_microstructure(
    rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute one snapshot from 1-second recorder rows.

    Only rows at or before ``now`` are visible, so callers cannot accidentally
    use future data in replay.
    """
    cutoff = now or datetime.now(UTC)
    visible: list[tuple[datetime, dict[str, Any]]] = []
    for row in rows:
        stamp = _parse_time(row.get("timestamp"))
        if stamp is not None and stamp <= cutoff:
            visible.append((stamp, row))
    if not visible:
        return {
            "samples": 0,
            "spread_bps": 0.0,
            "book_imbalance": 0.0,
            "book_pressure_change": 0.0,
            "trade_imbalance_1s": 0.0,
            "trade_imbalance_5s": 0.0,
            "trade_imbalance_30s": 0.0,
            "trade_intensity": 0.0,
            "realized_vol_30s": 0.0,
            "mark_basis_bps": 0.0,
            "last_trade_price": 0.0,
            "best_bid": 0.0,
            "best_ask": 0.0,
            "depth_bid_5": 0.0,
            "depth_ask_5": 0.0,
            "liquidity_ok": False,
            "microstructure_score": 0.0,
        }
    visible.sort(key=lambda item: item[0])
    ordered = [row for _, row in visible]
    latest = ordered[-1]

    def window(count: int) -> list[dict[str, Any]]:
        return ordered[-max(1, count) :]

    def trade_imbalance(count: int) -> float:
        part = window(count)
        return _imbalance(
            sum(_number(row.get("buy_volume")) for row in part),
            sum(_number(row.get("sell_volume")) for row in part),
        )

    bid = _number(latest.get("bid"))
    ask = _number(latest.get("ask"))
    mark = _number(latest.get("mark_price"))
    mid = (bid + ask) / 2.0 if bid > 0 and ask > 0 else 0.0
    spread_bps = ((ask - bid) / mid * 10_000.0) if mid > 0 else 0.0
    depth_bid = sum(_number(row.get("depth_bid_5")) for row in window(1))
    depth_ask = sum(_number(row.get("depth_ask_5")) for row in window(1))
    total_depth = depth_bid + depth_ask
    book_imbalance = _imbalance(depth_bid, depth_ask)

    marks = [_number(row.get("mark_price")) for row in window(31)]
    marks = [value for value in marks if value > 0]
    if len(marks) >= 3:
        returns = np.diff(np.asarray(marks, dtype="float64")) / np.asarray(
            marks[:-1], dtype="float64"
        )
        realized_vol = float(np.std(returns) * 100.0)
    else:
        realized_vol = 0.0

    trade_price = 0.0
    for row in reversed(window(5)):
        if _number(row.get("trade_count")) > 0 and _number(row.get("vwap")) > 0:
            trade_price = _number(row.get("vwap"))
            break

    trade_5 = trade_imbalance(5)
    trade_1 = trade_imbalance(1)
    trade_30 = trade_imbalance(30)
    book_pressure_change = book_imbalance - _number(window(5)[0].get("depth_imbalance"))
    basis_bps = ((mark - mid) / mid * 10_000.0) if mid > 0 and mark > 0 else 0.0
    micro_score = max(
        -1.0,
        min(1.0, 0.5 * book_imbalance + 0.35 * trade_5 + 0.15 * math.tanh(basis_bps / 5.0)),
    )
    return {
        "samples": len(ordered),
        "timestamp": latest.get("timestamp"),
        "spread_bps": spread_bps,
        "book_imbalance": book_imbalance,
        "book_pressure_change": max(-1.0, min(1.0, book_pressure_change)),
        "trade_imbalance_1s": trade_1,
        "trade_imbalance_5s": trade_5,
        "trade_imbalance_30s": trade_30,
        "trade_intensity": sum(_number(row.get("trade_count")) for row in window(5)) / 5.0,
        "realized_vol_30s": realized_vol,
        "mark_basis_bps": basis_bps,
        "last_trade_price": trade_price,
        "best_bid": bid,
        "best_ask": ask,
        "depth_bid_5": depth_bid,
        "depth_ask_5": depth_ask,
        "liquidity_ok": spread_bps > 0 and spread_bps <= 25.0 and total_depth > 0,
        "microstructure_score": micro_score,
    }


def load_stream_snapshots(
    settings: Settings,
    symbol: str,
    *,
    limit: int = 5000,
) -> list[dict[str, Any]]:
    """Load recorded 1-second snapshots for replay/tests."""
    safe = symbol.replace("/", "_")
    root = settings.resolve_path(settings.streaming.recorder_dir) / "1s" / safe
    if not root.exists():
        return []
    files = sorted(root.rglob("*.parquet"))
    if not files:
        return []
    frame = pd.concat((pd.read_parquet(path) for path in files), ignore_index=True)
    frame = frame.sort_values("timestamp").tail(max(1, limit))
    return frame.to_dict("records")
