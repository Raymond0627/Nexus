"""Tests for the three paper bot models and the symmetric directional labels."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from nexus.execution.bots import ensure_bots
from nexus.quant.dataset import directional_labels
from nexus.storage.db import Database


def _bars(count: int = 8) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "open_time": [datetime(2026, 11, 28, 0, index, tzinfo=UTC) for index in range(count)],
            "open": [100.0] * count,
            "high": [100.0] * count,
            "low": [100.0] * count,
            "close": [100.0] * count,
            "volume": [1.0] * count,
            "atr_pct": [0.0] * count,
        }
    )


def test_directional_labels_are_symmetric() -> None:
    frame = _bars()
    frame.loc[1, "high"] = 101.0  # row 0: long barrier first
    frame.loc[3, "low"] = 99.0  # rows 1 and 2: short barrier first

    labelled = directional_labels(frame, horizon=2, min_barrier=0.005, atr_multiple=0.0)

    assert labelled.loc[0, "direction_label"] == 2  # long
    assert labelled.loc[1, "direction_label"] == 0  # short
    assert labelled.loc[2, "direction_label"] == 0  # short
    assert labelled.loc[3:5, "direction_label"].eq(1).all()  # neutral, no barrier
    assert labelled.loc[6:, "direction_label"].isna().all()  # no forward window


def test_ensure_bots_creates_three_disabled_paper_accounts(test_settings) -> None:
    database = Database(test_settings.database_url)
    database.create_all()
    try:
        accounts = ensure_bots(test_settings, database)
        assert [account.key for account in accounts] == [
            "momentum",
            "sentiment",
            "ensemble",
        ]
        assert all(account.enabled is False for account in accounts)
        assert all(account.starting_balance == 10_000 for account in accounts)
        assert all(account.timeframe == "1m" for account in accounts)
        assert len({account.id for account in accounts}) == 3
    finally:
        database.dispose()


def test_set_bot_timeframe_persists(test_settings) -> None:
    from nexus.execution.bots import set_bot_timeframe

    database = Database(test_settings.database_url)
    database.create_all()
    try:
        ensure_bots(test_settings, database)
        result = set_bot_timeframe(test_settings, database, "momentum", "5m")
        assert result is not None
        assert result["timeframe"] == "5m"
        accounts = ensure_bots(test_settings, database)
        assert next(account for account in accounts if account.key == "momentum").timeframe == "5m"
        try:
            set_bot_timeframe(test_settings, database, "momentum", "2m")
        except ValueError:
            pass
        else:
            raise AssertionError("invalid timeframe should be rejected")
    finally:
        database.dispose()


def test_ev_gate_rejects_tiny_target() -> None:
    from nexus.core.settings import EvGateConfig
    from nexus.execution.ev_gate import evaluate_ev

    config = EvGateConfig(min_edge_multiple=0.0, min_tp_cost_multiple=3.0)
    result = evaluate_ev(
        p_win=0.5,
        tp_pct=0.15,
        stop_pct=0.15,
        hold_minutes=0.5,
        config=config,
        entry_fee_pct=0.05,
        exit_fee_pct=0.05,
        slippage_bps=2.0,
        require_probability_edge=True,
    )
    assert result.accepted is False
    assert result.tp_cost_multiple < 3.0


def test_ev_gate_accepts_strong_scalp() -> None:
    from nexus.core.settings import EvGateConfig
    from nexus.execution.ev_gate import evaluate_ev

    config = EvGateConfig(min_edge_multiple=0.0, min_tp_cost_multiple=3.0)
    result = evaluate_ev(
        p_win=0.9,
        tp_pct=0.5,
        stop_pct=0.3,
        hold_minutes=5.0,
        config=config,
        entry_fee_pct=0.05,
        exit_fee_pct=0.05,
        slippage_bps=2.0,
        require_probability_edge=True,
    )
    assert result.accepted is True
    assert result.net_edge_pct > 0


def test_bracket_presets_and_liquidation_guard() -> None:
    import pytest

    from nexus.execution.brackets import (
        BracketError,
        break_even_price,
        resolve_bracket,
        validate_liquidation_guard,
    )

    long_spec = resolve_bracket(
        side="long",
        entry_price=100.0,
        preset="scalp_05",
        atr_pct=1.0,
    )
    assert long_spec.stop_price == pytest.approx(99.7)
    assert long_spec.take_profit_price == pytest.approx(100.5)
    assert long_spec.max_hold_seconds == 300
    assert break_even_price("long", 100.0, 0.14) > 100.0

    short_spec = resolve_bracket(
        side="short",
        entry_price=100.0,
        preset="scalp_03",
        atr_pct=1.0,
    )
    assert short_spec.stop_price == pytest.approx(100.2)
    assert short_spec.take_profit_price == pytest.approx(99.7)

    vol_spec = resolve_bracket(
        side="long",
        entry_price=100.0,
        preset="volatility_scaled",
        atr_pct=0.5,
    )
    validate_liquidation_guard(
        long_spec,
        leverage=3.0,
        maintenance_margin_pct=0.5,
        max_fraction=0.3,
    )
    with pytest.raises(BracketError):
        validate_liquidation_guard(
            vol_spec,
            leverage=30.0,
            maintenance_margin_pct=0.5,
            max_fraction=0.3,
        )


def test_open_position_applies_ev_gate_and_bracket(test_settings) -> None:
    from sqlalchemy import select

    from nexus.execution.bots import _open_position
    from nexus.storage.models import BotAccount, EvDecision, MarketSnapshot

    database = Database(test_settings.database_url)
    database.create_all()
    try:
        accounts = ensure_bots(test_settings, database)
        account_id = next(account.id for account in accounts if account.key == "momentum")

        def signal(symbol: str, p_win: float) -> dict:
            return {
                "symbol": symbol,
                "asset": symbol.split("/")[0],
                "side": "long",
                "score": 0.8,
                "confidence": 0.8,
                "p_win": p_win,
                "bracket_preset": "scalp_05",
                "price": 60000.0,
                "technical": 0.8,
                "news": 0.0,
                "ai_news": 0.0,
                "onchain": 0.0,
                "derivative": 0.0,
                "macro": 0.0,
                "breadth": 0.1,
                "directional": None,
                "stop_distance": 0.003,
                "atr_pct": 0.0025,
                "reasons": ["integration test"],
            }

        with database.session() as session:
            account = session.get(BotAccount, account_id)
            assert account is not None
            account.timeframe = "1s"
            account.enabled = True
            session.add_all(
                [
                    MarketSnapshot(
                        symbol="BTC/USDT",
                        bid=59990.0,
                        ask=60010.0,
                        last_price=60000.0,
                        observed_at=pd.Timestamp("2026-11-29T07:30:00Z").to_pydatetime(),
                    ),
                    MarketSnapshot(
                        symbol="ETH/USDT",
                        bid=2999.0,
                        ask=3001.0,
                        last_price=3000.0,
                        observed_at=pd.Timestamp("2026-11-29T07:30:00Z").to_pydatetime(),
                    ),
                ]
            )
            session.flush()
            accepted = _open_position(
                session, test_settings, None, account, signal("BTC/USDT", 0.9)
            )
            account.last_ev_log_minute = ""
            rejected = _open_position(
                session, test_settings, None, account, signal("ETH/USDT", 0.5)
            )
            assert accepted is not None
            assert accepted.bracket_id
            assert accepted.stop_price < accepted.entry_price < accepted.take_profit_price
            assert rejected is None
            decisions = session.scalars(select(EvDecision)).all()
            assert any(item.accepted for item in decisions)
            assert any(not item.accepted for item in decisions)
    finally:
        database.dispose()


def test_ev_gate_monitors_candle_edge_but_enforces_tp_multiple() -> None:
    from nexus.core.settings import EvGateConfig
    from nexus.execution.ev_gate import evaluate_ev

    config = EvGateConfig(min_edge_multiple=0.0, min_tp_cost_multiple=3.0)
    result = evaluate_ev(
        p_win=0.5,
        tp_pct=2.5,
        stop_pct=2.5,
        hold_minutes=30.0,
        config=config,
        entry_fee_pct=0.05,
        exit_fee_pct=0.05,
        slippage_bps=2.0,
        require_probability_edge=False,
    )
    assert result.accepted is True
    assert result.net_edge_pct < 0
    assert "edge monitor" in result.reason


def test_maker_fill_conditions() -> None:
    from nexus.execution.bots import _maker_limit_fill

    micro = {"best_bid": 100.0, "best_ask": 100.1, "last_trade_price": 100.0}
    limit, filled = _maker_limit_fill("long", micro)
    assert limit == 100.0
    assert filled is True
    _, filled = _maker_limit_fill("short", micro)
    assert filled is False

    micro = {"best_bid": 100.0, "best_ask": 100.1, "last_trade_price": 100.1}
    _, filled = _maker_limit_fill("short", micro)
    assert filled is True
    _, filled = _maker_limit_fill("long", micro)
    assert filled is False

    assert _maker_limit_fill("long", {}) == (0.0, False)
