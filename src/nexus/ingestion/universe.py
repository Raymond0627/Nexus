"""Build the liquid top-N universe from Binance public metadata."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from nexus.adapters.exchanges.binance import BinancePublicClient
from nexus.core.settings import Settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UniverseAsset:
    symbol: str
    base: str
    quote: str
    binance_symbol: str
    rank: int
    last_price: float
    quote_volume: float
    change_24h_pct: float
    bid: float
    ask: float
    spread_bps: float
    liquidity_status: str = "ok"

    def as_db_row(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "exchange_symbol": self.binance_symbol,
            "base": self.base,
            "quote": self.quote,
            "exchange": "binance",
            "rank": self.rank,
            "active": True,
            "liquidity_status": self.liquidity_status,
        }

    def as_snapshot_row(self, observed_at: datetime | None = None) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "bid": self.bid,
            "ask": self.ask,
            "spread_bps": self.spread_bps,
            "last_price": self.last_price,
            "quote_volume": self.quote_volume,
            "change_24h_pct": self.change_24h_pct,
            "observed_at": observed_at or datetime.now(UTC),
        }


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _is_excluded_base(base: str, config, known_crypto_symbols: set[str] | None = None) -> bool:  # noqa: ANN001
    upper = base.upper()
    if upper in {item.upper() for item in config.exclude_bases}:
        return True
    if known_crypto_symbols and base.lower() not in known_crypto_symbols:
        return True
    if config.exclude_leveraged_tokens:
        for suffix in config.leveraged_suffixes:
            if upper.endswith(suffix.upper()):
                return True
    return False


def build_universe(
    exchange_info: dict[str, Any],
    tickers: Sequence[dict[str, Any]],
    config,  # noqa: ANN001 - UniverseConfig
    *,
    quote_asset: str | None = None,
    known_crypto_symbols: set[str] | None = None,
) -> list[UniverseAsset]:
    """Filter and rank tradable spot pairs by 24h quote volume."""
    quote = (quote_asset or config.quote_asset).upper()
    ticker_map = {str(item.get("symbol", "")): item for item in tickers}
    candidates: list[UniverseAsset] = []

    for info in exchange_info.get("symbols", []):
        if str(info.get("status", "")).upper() != "TRADING":
            continue
        if str(info.get("quoteAsset", "")).upper() != quote:
            continue
        if info.get("isSpotTradingAllowed") is False:
            continue
        base = str(info.get("baseAsset", "")).upper()
        binance_symbol = str(info.get("symbol", "")).upper()
        if not base or not binance_symbol:
            continue
        if _is_excluded_base(base, config, known_crypto_symbols):
            continue

        ticker = ticker_map.get(binance_symbol)
        if not ticker:
            continue

        quote_volume = _number(ticker.get("quoteVolume"))
        bid = _number(ticker.get("bidPrice"))
        ask = _number(ticker.get("askPrice"))
        last = _number(ticker.get("lastPrice"))
        if quote_volume < config.min_24h_quote_volume or last <= 0:
            continue
        if bid <= 0 or ask <= 0 or ask < bid:
            continue
        mid = (bid + ask) / 2
        spread_bps = ((ask - bid) / mid) * 10_000 if mid else float("inf")
        if spread_bps > config.max_spread_bps:
            continue

        candidates.append(
            UniverseAsset(
                symbol=f"{base}/{quote}",
                base=base,
                quote=quote,
                binance_symbol=binance_symbol,
                rank=0,
                last_price=last,
                quote_volume=quote_volume,
                change_24h_pct=_number(ticker.get("priceChangePercent")),
                bid=bid,
                ask=ask,
                spread_bps=spread_bps,
            )
        )

    candidates.sort(key=lambda item: item.quote_volume, reverse=True)
    ranked = candidates[: config.target_count]
    return [
        UniverseAsset(
            symbol=item.symbol,
            base=item.base,
            quote=item.quote,
            binance_symbol=item.binance_symbol,
            rank=index,
            last_price=item.last_price,
            quote_volume=item.quote_volume,
            change_24h_pct=item.change_24h_pct,
            bid=item.bid,
            ask=item.ask,
            spread_bps=item.spread_bps,
        )
        for index, item in enumerate(ranked, start=1)
    ]


def _save_raw(settings: Settings, name: str, payload: Any) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    directory = settings.raw_dir / "binance"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}-{stamp}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def fetch_universe(
    client: BinancePublicClient,
    settings: Settings,
    *,
    save_raw: bool = True,
) -> list[UniverseAsset]:
    """Fetch public metadata and return the filtered universe."""
    exchange_info = client.exchange_info()
    tickers = client.ticker_24h()
    if save_raw:
        _save_raw(settings, "exchange_info", exchange_info)
        _save_raw(settings, "ticker_24h", tickers)

    known_symbols: set[str] = set()
    try:
        from nexus.adapters.market.coingecko import CoinGeckoClient

        with CoinGeckoClient(
            base_url=settings.providers.coingecko_base_url,
            timeout=settings.providers.request_timeout_seconds,
            cache_path=settings.raw_dir / "coingecko" / "coins_list.json",
        ) as gecko:
            known_symbols = gecko.coin_symbols()
    except Exception as exc:  # pragma: no cover - optional provider
        logger.warning("CoinGecko crypto whitelist unavailable: %s", exc)

    universe = build_universe(
        exchange_info,
        tickers,
        settings.universe,
        known_crypto_symbols=known_symbols or None,
    )
    if not universe:
        raise RuntimeError(
            "Universe is empty. Check Binance availability, filters, and quote asset."
        )
    logger.info(
        "Universe built: %d assets (top %s by 24h quote volume, crypto whitelist=%s)",
        len(universe),
        settings.universe.quote_asset,
        bool(known_symbols),
    )
    return universe


def save_universe_json(settings: Settings, universe: Iterable[UniverseAsset]) -> Path:
    path = settings.parquet_dir.parent / "processed" / "universe.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps([asdict(item) for item in universe], indent=2),
        encoding="utf-8",
    )
    return path


def load_universe_json(settings: Settings) -> list[UniverseAsset]:
    path = settings.parquet_dir.parent / "processed" / "universe.json"
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [UniverseAsset(**item) for item in payload]
