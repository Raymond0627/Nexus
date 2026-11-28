"""Binance public market-data adapter.

Only public, read-only endpoints are used. No API key or trading permission is
required, and no order endpoints exist in this module.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
import pandas as pd

logger = logging.getLogger(__name__)


class BinanceAPIError(RuntimeError):
    """Raised when Binance returns an error or unusable payload."""


KLINE_COLUMNS = [
    "open_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "close_time",
    "quote_volume",
    "trades",
    "taker_buy_base",
    "taker_buy_quote",
    "ignore",
]


def interval_to_timedelta(interval: str) -> pd.Timedelta:
    """Convert Binance interval notation to a pandas Timedelta."""
    units = {"m": "min", "h": "h", "d": "D", "w": "W", "M": "ME"}
    if len(interval) < 2 or interval[-1] not in units:
        raise ValueError(f"Unsupported Binance interval: {interval!r}")
    amount = int(interval[:-1])
    return pd.Timedelta(amount, unit=units[interval[-1]])


def parse_klines(payload: Iterable[Iterable[Any]]) -> pd.DataFrame:
    """Convert the Binance kline array format into a typed dataframe."""
    rows = list(payload)
    if not rows:
        return pd.DataFrame(columns=[c for c in KLINE_COLUMNS if c != "ignore"])
    frame = pd.DataFrame(rows, columns=KLINE_COLUMNS)
    frame = frame.drop(columns=["ignore"])
    frame["open_time"] = pd.to_datetime(frame["open_time"], unit="ms", utc=True)
    frame["close_time"] = pd.to_datetime(frame["close_time"], unit="ms", utc=True)
    for column in (
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_volume",
        "taker_buy_base",
        "taker_buy_quote",
    ):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["trades"] = pd.to_numeric(frame["trades"], errors="coerce").fillna(0).astype("int64")
    return frame.sort_values("open_time").drop_duplicates("open_time").reset_index(drop=True)


@dataclass(frozen=True)
class KlinePage:
    frame: pd.DataFrame
    next_start_ms: int | None


class BinancePublicClient:
    """Small synchronous client with retry, timeout, and rate limiting."""

    def __init__(
        self,
        base_url: str = "https://api.binance.com",
        *,
        timeout: float = 20.0,
        max_retries: int = 3,
        min_interval_seconds: float = 0.15,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.min_interval_seconds = min_interval_seconds
        self._last_request = 0.0
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "NEXUS-Crypto-AI/0.1 (local research)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> BinancePublicClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.min_interval_seconds:
            time.sleep(self.min_interval_seconds - elapsed)
        self._last_request = time.monotonic()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                time.sleep(min(8.0, 0.75 * (2**attempt)))
                continue

            if response.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else min(8.0, 0.75 * (2**attempt))
                logger.warning(
                    "Binance %s returned %s; retrying in %.1fs", path, response.status_code, delay
                )
                time.sleep(delay)
                continue

            if response.status_code >= 400:
                try:
                    detail = response.json()
                except ValueError:
                    detail = response.text[:200]
                raise BinanceAPIError(
                    f"Binance {path} failed with {response.status_code}: {detail}"
                )

            try:
                return response.json()
            except ValueError as exc:
                raise BinanceAPIError(f"Binance {path} returned non-JSON data") from exc

        raise BinanceAPIError(f"Binance {path} failed after retries: {last_error}")

    def exchange_info(self) -> dict[str, Any]:
        return self._get("/api/v3/exchangeInfo")

    def ticker_24h(self) -> list[dict[str, Any]]:
        payload = self._get("/api/v3/ticker/24hr")
        if not isinstance(payload, list):
            raise BinanceAPIError("Unexpected 24h ticker payload")
        return payload

    def klines(
        self,
        symbol: str,
        interval: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        limit: int = 1000,
    ) -> pd.DataFrame:
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": limit}
        if start_ms is not None:
            params["startTime"] = start_ms
        if end_ms is not None:
            params["endTime"] = end_ms
        return parse_klines(self._get("/api/v3/klines", params))

    def download_klines(
        self,
        symbol: str,
        interval: str,
        start: datetime,
        end: datetime,
        *,
        max_pages: int = 500,
    ) -> pd.DataFrame:
        """Download every kline in ``[start, end)``, paginating at 1000 rows."""
        start_time = start.astimezone(UTC)
        end_time = end.astimezone(UTC)
        start_ms = int(start_time.timestamp() * 1000)
        end_ms = int(end_time.timestamp() * 1000)
        step = interval_to_timedelta(interval)
        pages: list[pd.DataFrame] = []

        for _ in range(max_pages):
            if start_ms >= end_ms:
                break
            batch = self.klines(
                symbol,
                interval,
                start_ms=start_ms,
                end_ms=end_ms,
                limit=1000,
            )
            if batch.empty:
                break
            pages.append(batch)
            last_open = int(batch["open_time"].iloc[-1].timestamp() * 1000)
            next_ms = last_open + int(step.total_seconds() * 1000)
            if next_ms <= start_ms:
                break
            start_ms = next_ms
            if len(batch) < 1000:
                break

        if not pages:
            return pd.DataFrame(columns=[c for c in KLINE_COLUMNS if c != "ignore"])
        return (
            pd.concat(pages, ignore_index=True)
            .drop_duplicates("open_time")
            .sort_values("open_time")
            .reset_index(drop=True)
        )


def symbol_to_pair(symbol: str, base: str, quote: str) -> str:
    """``BTCUSDT`` + metadata -> ``BTC/USDT``."""
    return f"{base.upper()}/{quote.upper()}"
