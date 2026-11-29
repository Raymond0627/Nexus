"""Fast public mark-price and funding feed for the paper futures account."""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FuturesQuote:
    symbol: str
    mark_price: float
    index_price: float
    funding_rate: float
    next_funding_time: datetime | None
    updated_at: datetime


class FuturesMarkFeed:
    """Poll Binance USD-M premiumIndex and keep the latest mark in memory."""

    def __init__(
        self,
        *,
        base_url: str = "https://fapi.binance.com",
        symbols: list[str],
        refresh_seconds: int = 5,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.symbols = list(symbols)
        self._include_all = not self.symbols
        self._by_exchange = {symbol.replace("/", "").upper(): symbol.upper() for symbol in symbols}
        self.refresh_seconds = max(2, int(refresh_seconds))
        self._quotes: dict[str, FuturesQuote] = {}
        self._history: dict[str, deque[tuple[datetime, float]]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "nexus-crypto-ai/0.1.0 (paper futures marks)"},
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def refresh_once(self) -> int:
        response = self._client.get("/fapi/v1/premiumIndex")
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            return 0
        now = datetime.now(UTC)
        fresh: dict[str, FuturesQuote] = {}
        for item in payload:
            if not isinstance(item, dict):
                continue
            exchange_symbol = str(item.get("symbol", "")).upper()
            if self._include_all:
                symbol = (
                    f"{exchange_symbol[:-4]}/USDT" if exchange_symbol.endswith("USDT") else None
                )
            else:
                symbol = self._by_exchange.get(exchange_symbol)
            if symbol is None:
                continue
            try:
                mark = float(item.get("markPrice", 0.0))
                index = float(item.get("indexPrice", mark))
                funding = float(item.get("lastFundingRate", 0.0))
            except (TypeError, ValueError):
                continue
            if mark <= 0:
                continue
            next_ms = item.get("nextFundingTime")
            next_time = datetime.fromtimestamp(int(next_ms) / 1000.0, tz=UTC) if next_ms else None
            fresh[symbol] = FuturesQuote(
                symbol=symbol,
                mark_price=mark,
                index_price=index,
                funding_rate=funding,
                next_funding_time=next_time,
                updated_at=now,
            )
        if fresh:
            with self._lock:
                self._quotes.update(fresh)
                for symbol, quote in fresh.items():
                    history = self._history.setdefault(symbol, deque(maxlen=300))
                    history.append((now, quote.mark_price))
        return len(fresh)

    def ingest_quote(
        self,
        *,
        symbol: str,
        mark_price: float,
        index_price: float,
        funding_rate: float,
        next_funding_time: datetime | None,
        updated_at: datetime | None = None,
    ) -> None:
        """Push a stream quote into the same in-memory cache used by REST."""
        if mark_price <= 0:
            return
        stamp = updated_at or datetime.now(UTC)
        quote = FuturesQuote(
            symbol=symbol.upper(),
            mark_price=float(mark_price),
            index_price=float(index_price or mark_price),
            funding_rate=float(funding_rate or 0.0),
            next_funding_time=next_funding_time,
            updated_at=stamp,
        )
        with self._lock:
            self._quotes[quote.symbol] = quote
            history = self._history.setdefault(quote.symbol, deque(maxlen=300))
            history.append((stamp, quote.mark_price))

    def quote(self, symbol: str) -> FuturesQuote | None:
        with self._lock:
            return self._quotes.get(symbol.upper())

    def quotes(self) -> dict[str, FuturesQuote]:
        with self._lock:
            return dict(self._quotes)

    def history(self, symbol: str, limit: int = 300) -> list[tuple[datetime, float]]:
        with self._lock:
            values = self._history.get(symbol.upper(), deque())
            return list(values)[-max(1, limit) :]

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="nexus-futures-marks",
            daemon=True,
        )
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh_once()
            except Exception as exc:  # pragma: no cover - network boundary
                logger.warning("Futures mark refresh failed: %s", exc)
            if self._stop.wait(self.refresh_seconds):
                return

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None


def quote_dict(quote: FuturesQuote | None) -> dict[str, Any] | None:
    if quote is None:
        return None
    return {
        "symbol": quote.symbol,
        "mark_price": quote.mark_price,
        "index_price": quote.index_price,
        "funding_rate": quote.funding_rate,
        "next_funding_time": quote.next_funding_time.isoformat()
        if quote.next_funding_time
        else None,
        "updated_at": quote.updated_at.isoformat(),
        "age_seconds": max(0.0, (datetime.now(UTC) - quote.updated_at).total_seconds()),
    }
