"""Cost-aware event study for the long-only prediction baseline."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

import numpy as np
import pandas as pd

from nexus.core.settings import Settings


def round_trip_cost_pct(settings: Settings) -> float:
    fee = settings.trading.fee_pct / 100.0
    slippage = settings.trading.slippage_bps / 10_000.0
    return 2.0 * fee + 2.0 * slippage


def event_study(
    test: pd.DataFrame,
    probabilities: np.ndarray,
    settings: Settings,
    *,
    threshold: float,
    horizon: int = 8,
) -> dict[str, Any]:
    """Simulate non-overlapping long trades on the chronological holdout.

    Trades from different assets can overlap in calendar time, so the result is
    a trade-sequence estimate rather than a portfolio equity curve. It is still
    cost-aware and uses only out-of-sample probabilities.
    """
    frame = test.copy()
    frame["probability"] = probabilities
    cost = round_trip_cost_pct(settings)
    candidates = frame[frame["probability"] >= threshold].sort_values(["asset", "open_time"])
    trades: list[dict[str, Any]] = []
    horizon_delta = timedelta(hours=horizon)

    for asset, group in candidates.groupby("asset", sort=True):
        next_allowed: pd.Timestamp | None = None
        for row in group.itertuples(index=False):
            opened = pd.Timestamp(row.open_time)
            if next_allowed is not None and opened < next_allowed:
                continue
            forward = float(row.forward_return)
            if not math.isfinite(forward):
                continue
            net = forward - cost
            trades.append(
                {
                    "asset": asset,
                    "open_time": opened.isoformat(),
                    "probability": float(row.probability),
                    "gross_return": forward,
                    "net_return": net,
                    "win": net > 0,
                }
            )
            next_allowed = opened + horizon_delta

    if not trades:
        return {
            "trade_count": 0,
            "note": "No long trades cleared the threshold in the holdout.",
            "cost_pct": cost * 100.0,
            "threshold": threshold,
        }

    trades.sort(key=lambda item: item["open_time"])
    returns = np.array([trade["net_return"] for trade in trades], dtype="float64")
    gross_profit = float(returns[returns > 0].sum())
    gross_loss = float(-returns[returns < 0].sum())
    equity = 1.0
    peak = 1.0
    max_drawdown = 0.0
    curve = [{"trade": 0, "equity": 1.0, "drawdown": 0.0}]
    for index, trade in enumerate(trades, start=1):
        equity *= 1.0 + float(trade["net_return"])
        peak = max(peak, equity)
        drawdown = (equity / peak - 1.0) * 100.0
        max_drawdown = min(max_drawdown, drawdown)
        curve.append(
            {
                "trade": index,
                "equity": round(equity, 6),
                "drawdown": round(drawdown, 4),
            }
        )

    return {
        "trade_count": len(trades),
        "win_rate": float(np.mean(returns > 0)),
        "average_net_return_pct": float(np.mean(returns) * 100.0),
        "median_net_return_pct": float(np.median(returns) * 100.0),
        "total_return_pct": (equity - 1.0) * 100.0,
        "max_drawdown_pct": max_drawdown,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "cost_pct": cost * 100.0,
        "threshold": threshold,
        "holding_hours": horizon,
        "note": "Out-of-sample, non-overlapping per asset; not a portfolio simulation.",
        "equity_curve": curve[-500:],
        "trades": trades[-50:],
    }
