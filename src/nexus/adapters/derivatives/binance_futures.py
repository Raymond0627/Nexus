"""Binance USD-M futures public endpoints (no API key required)."""

from __future__ import annotations

import logging
import time
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class BinanceFuturesError(RuntimeError):
    pass


class BinanceFuturesClient:
    def __init__(
        self,
        base_url: str = "https://fapi.binance.com",
        *,
        timeout: float = 15.0,
        max_retries: int = 2,
        min_interval_seconds: float = 0.12,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.max_retries = max_retries
        self.min_interval_seconds = min_interval_seconds
        self._last_request = 0.0
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "NEXUS-Crypto-AI/0.1 (public futures data)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> BinanceFuturesClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            elapsed = time.monotonic() - self._last_request
            if elapsed < self.min_interval_seconds:
                time.sleep(self.min_interval_seconds - elapsed)
            self._last_request = time.monotonic()
            try:
                response = self._client.get(path, params=params)
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                time.sleep(0.5 * (2**attempt))
                continue
            if response.status_code in {429, 500, 502, 503, 504} and attempt < self.max_retries:
                time.sleep(0.75 * (2**attempt))
                continue
            if response.status_code >= 400:
                raise BinanceFuturesError(
                    f"Binance futures {path} failed: {response.status_code} {response.text[:160]}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise BinanceFuturesError(f"Binance futures {path} returned non-JSON") from exc
        raise BinanceFuturesError(f"Binance futures {path} failed after retries: {last_error}")

    def fetch_metrics(self, symbol: str) -> dict[str, float] | None:
        """Return current funding/OI/positioning for one futures symbol.

        Returns ``None`` when the symbol has no USD-M futures market.
        """
        try:
            premium = self._get("/fapi/v1/premiumIndex", {"symbol": symbol})
            open_interest = self._get("/fapi/v1/openInterest", {"symbol": symbol})
            long_short = self._get(
                "/futures/data/globalLongShortAccountRatio",
                {"symbol": symbol, "period": "1h", "limit": 1},
            )
            taker = self._get(
                "/futures/data/takerlongshortRatio",
                {"symbol": symbol, "period": "1h", "limit": 1},
            )
        except BinanceFuturesError as exc:
            logger.info("No derivatives data for %s: %s", symbol, exc)
            return None

        if not isinstance(premium, dict) or not isinstance(open_interest, dict):
            return None
        ratio_row = long_short[0] if isinstance(long_short, list) and long_short else {}
        taker_row = taker[0] if isinstance(taker, list) and taker else {}
        try:
            return {
                "funding_rate": float(premium.get("lastFundingRate", 0.0)),
                "mark_price": float(premium.get("markPrice", 0.0)),
                "open_interest": float(open_interest.get("openInterest", 0.0)),
                "long_short_ratio": float(ratio_row.get("longShortRatio", 0.0)),
                "taker_buy_sell_ratio": float(taker_row.get("buySellRatio", 0.0)),
            }
        except (TypeError, ValueError):
            return None
