"""Fee-aware expected-value gate for paper bot entries."""

from __future__ import annotations

from dataclasses import dataclass

from nexus.core.settings import EvGateConfig


@dataclass(frozen=True)
class EvResult:
    p_win: float
    tp_pct: float
    stop_pct: float
    hold_minutes: float
    expected_gross_pct: float
    cost_pct: float
    net_edge_pct: float
    min_required_edge_pct: float
    tp_cost_multiple: float
    accepted: bool
    reason: str
    cost_breakdown: dict[str, float]

    @property
    def summary(self) -> str:
        return (
            f"EV p={self.p_win:.3f} tp={self.tp_pct:.4f}% stop={self.stop_pct:.4f}% "
            f"gross={self.expected_gross_pct:+.4f}% cost={self.cost_pct:.4f}% "
            f"net={self.net_edge_pct:+.4f}% tp/cost={self.tp_cost_multiple:.2f}x"
        )


def evaluate_ev(
    *,
    p_win: float,
    tp_pct: float,
    stop_pct: float,
    hold_minutes: float,
    config: EvGateConfig,
    order_type: str = "taker",
    entry_fee_pct: float,
    exit_fee_pct: float,
    slippage_bps: float,
    funding_rate_pct: float = 0.0,
    require_probability_edge: bool | None = None,
) -> EvResult:
    """Compute net edge after fees, slippage, and expected funding.

    ``p_win`` is the probability that the take-profit is reached before the
    stop. The caller supplies the model- or signal-derived estimate; this module
    deliberately keeps the accounting deterministic and auditable.
    """
    p_win = max(0.0, min(1.0, float(p_win)))
    tp_pct = max(0.0, float(tp_pct))
    stop_pct = max(0.0, float(stop_pct))
    hold_minutes = max(0.0, float(hold_minutes))
    order_type = order_type.lower()
    if order_type == "maker":
        entry_fee = float(entry_fee_pct)
        exit_fee = float(exit_fee_pct)
    else:
        entry_fee = float(entry_fee_pct)
        exit_fee = float(exit_fee_pct)

    slippage_pct = max(0.0, float(slippage_bps) / 100.0) * 2.0
    expected_funding_pct = max(0.0, float(funding_rate_pct)) * (
        hold_minutes / max(1.0, float(config.funding_period_hours) * 60.0)
    )
    cost_pct = entry_fee + exit_fee + slippage_pct + expected_funding_pct
    expected_gross_pct = p_win * tp_pct - (1.0 - p_win) * stop_pct
    net_edge_pct = expected_gross_pct - cost_pct
    min_required_edge_pct = float(config.min_edge_multiple) * cost_pct
    tp_cost_multiple = (tp_pct / cost_pct) if cost_pct > 0 else 0.0
    tp_ok = tp_pct >= float(config.min_tp_cost_multiple) * cost_pct
    edge_ok = net_edge_pct >= min_required_edge_pct
    if require_probability_edge is None:
        require_probability_edge = True
    accepted = tp_ok and (edge_ok or not require_probability_edge)

    reasons: list[str] = []
    if not config.enabled:
        reasons.append("EV gate disabled")
        accepted = True
    elif not tp_ok:
        reasons.append(
            f"TP {tp_pct:.3f}% below {config.min_tp_cost_multiple:.1f}x cost ({cost_pct:.3f}%)"
        )
    elif not edge_ok and require_probability_edge:
        reasons.append(f"net edge {net_edge_pct:+.3f}% below required {min_required_edge_pct:.3f}%")
    elif not edge_ok:
        reasons.append(
            f"edge monitor: net {net_edge_pct:+.3f}% below "
            f"{min_required_edge_pct:.3f}% (enforcement pending calibration)"
        )
    else:
        reasons.append("accepted")

    return EvResult(
        p_win=p_win,
        tp_pct=tp_pct,
        stop_pct=stop_pct,
        hold_minutes=hold_minutes,
        expected_gross_pct=expected_gross_pct,
        cost_pct=cost_pct,
        net_edge_pct=net_edge_pct,
        min_required_edge_pct=min_required_edge_pct,
        tp_cost_multiple=tp_cost_multiple,
        accepted=accepted,
        reason="; ".join(reasons),
        cost_breakdown={
            "entry_fee_pct": entry_fee,
            "exit_fee_pct": exit_fee,
            "slippage_pct": slippage_pct,
            "expected_funding_pct": expected_funding_pct,
        },
    )
