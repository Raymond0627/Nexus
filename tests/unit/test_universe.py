"""Universe filtering and ranking tests."""

from __future__ import annotations

import pytest

from nexus.core.settings import UniverseConfig
from nexus.ingestion.universe import build_universe


def _info(symbol: str, base: str, quote: str = "USDT", status: str = "TRADING") -> dict:
    return {
        "symbol": symbol,
        "status": status,
        "baseAsset": base,
        "quoteAsset": quote,
        "isSpotTradingAllowed": True,
    }


def _ticker(
    symbol: str,
    volume: float,
    *,
    last: float = 100.0,
    spread: float = 0.02,
    change: float = 1.0,
) -> dict:
    return {
        "symbol": symbol,
        "quoteVolume": str(volume),
        "lastPrice": str(last),
        "bidPrice": str(last - spread / 2),
        "askPrice": str(last + spread / 2),
        "priceChangePercent": str(change),
    }


def test_universe_filters_and_ranks() -> None:
    exchange_info = {
        "symbols": [
            _info("BTCUSDT", "BTC"),
            _info("ETHUSDT", "ETH"),
            _info("SOLUSDT", "SOL"),
            _info("JUPUSDT", "JUP"),
            _info("USDCUSDT", "USDC"),
            _info("BTC3LUSDT", "BTC3L"),
            _info("LOWUSDT", "LOW"),
            _info("WIDEUSDT", "WIDE"),
            _info("OLDUSDT", "OLD", status="BREAK"),
            _info("EURUSDT", "EUR", quote="EUR"),
        ]
    }
    tickers = [
        _ticker("BTCUSDT", 1_000_000_000),
        _ticker("ETHUSDT", 500_000_000),
        _ticker("SOLUSDT", 300_000_000),
        _ticker("JUPUSDT", 200_000_000),
        _ticker("USDCUSDT", 900_000_000),
        _ticker("BTC3LUSDT", 800_000_000),
        _ticker("LOWUSDT", 1_000_000),
        _ticker("WIDEUSDT", 700_000_000, spread=1.0),
        _ticker("OLDUSDT", 600_000_000),
        _ticker("EURUSDT", 600_000_000),
    ]
    config = UniverseConfig(
        target_count=10,
        quote_asset="USDT",
        min_24h_quote_volume=5_000_000,
        max_spread_bps=25,
        exclude_bases=["USDC", "FDUSD"],
        leveraged_suffixes=["3L", "3S", "5L", "5S", "BULL", "BEAR"],
    )

    universe = build_universe(exchange_info, tickers, config)

    assert [item.symbol for item in universe] == [
        "BTC/USDT",
        "ETH/USDT",
        "SOL/USDT",
        "JUP/USDT",
    ]
    assert [item.rank for item in universe] == [1, 2, 3, 4]
    assert universe[0].binance_symbol == "BTCUSDT"
    assert universe[0].spread_bps == pytest.approx(2.0)
    assert universe[0].as_db_row()["exchange_symbol"] == "BTCUSDT"


def test_target_count_is_respected() -> None:
    exchange_info = {"symbols": [_info("BTCUSDT", "BTC"), _info("ETHUSDT", "ETH")]}
    tickers = [_ticker("BTCUSDT", 10_000_000), _ticker("ETHUSDT", 9_000_000)]
    config = UniverseConfig(target_count=1, min_24h_quote_volume=0, max_spread_bps=100)

    universe = build_universe(exchange_info, tickers, config)
    assert len(universe) == 1
    assert universe[0].symbol == "BTC/USDT"
