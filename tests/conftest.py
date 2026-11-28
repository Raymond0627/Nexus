"""Pytest configuration and shared fixtures."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture()
def sample_candles() -> pd.DataFrame:
    """400 deterministic hourly candles with a mild uptrend."""
    rng = np.random.default_rng(42)
    end = datetime(2026, 11, 27, 12, tzinfo=UTC)
    rows = []
    price = 100.0
    for index in range(400):
        open_time = end - timedelta(hours=400 - index)
        price *= 1.0 + float(rng.normal(0.0005, 0.008))
        close = price * (1.0 + float(rng.normal(0.0, 0.002)))
        high = max(price, close) * 1.004
        low = min(price, close) * 0.996
        rows.append(
            {
                "open_time": open_time,
                "close_time": open_time + timedelta(hours=1) - timedelta(milliseconds=1),
                "open": price,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1000.0 + index * 3.0,
                "quote_volume": 100_000.0 + index * 500.0,
                "trades": 100 + index,
            }
        )
    return pd.DataFrame(rows)


@pytest.fixture()
def test_settings(tmp_path: Path):
    from nexus.core.settings import (
        AnalysisConfig,
        AppConfig,
        LoggingConfig,
        Settings,
        StorageConfig,
    )

    return Settings(
        app=AppConfig(environment="test", dashboard_origin="http://127.0.0.1:5173"),
        analysis=AnalysisConfig(
            scheduler_enabled=False,
            base_timeframe="1h",
            timeframes=["1h", "4h", "1d"],
            history_days=30,
        ),
        storage=StorageConfig(
            database_path=str(tmp_path / "nexus.sqlite"),
            parquet_dir=str(tmp_path / "parquet"),
            raw_dir=str(tmp_path / "raw"),
        ),
        logging=LoggingConfig(level="WARNING", file=str(tmp_path / "nexus.log")),
    )
