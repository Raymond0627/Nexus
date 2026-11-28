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
