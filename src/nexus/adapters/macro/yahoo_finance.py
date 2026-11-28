"""Free macro proxies from Yahoo Finance public chart endpoints.

Only daily index/yield levels are stored. No paid market-data feed or API key
is used. If Yahoo is unavailable, the engine reports missing coverage instead
of inventing values.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class YahooFinanceError(RuntimeError):
    pass


class YahooFinanceClient:
    def __init__(
        self,
        base_url: str = "https://query1.finance.yahoo.com",
        *,
        timeout: float = 20.0,
        range_: str = "1mo",
        interval: str = "1d",
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.range = range_
        self.interval = interval
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (NEXUS local research)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> YahooFinanceClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def chart(self, symbol: str) -> dict[str, Any] | None:
        try:
            response = self._client.get(
                f"/v8/finance/chart/{symbol}",
                params={"range": self.range, "interval": self.interval},
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Yahoo chart %s failed: %s", symbol, exc)
            return None
        result = (payload.get("chart") or {}).get("result") or []
        return result[0] if result else None

    def latest(self, symbol: str) -> tuple[float, float] | None:
        result = self.chart(symbol)
        if not result:
            return None
        meta = result.get("meta") or {}
        latest = meta.get("regularMarketPrice")
        previous = meta.get("previousClose") or meta.get("chartPreviousClose")
        closes = ((result.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []
        clean = [float(value) for value in closes if value is not None]
        if latest is None and clean:
            latest = clean[-1]
        if previous is None and len(clean) >= 2:
            previous = clean[-2]
        if latest is None:
            return None
        latest = float(latest)
        previous = float(previous) if previous else latest
        change = ((latest / previous) - 1.0) * 100.0 if previous else 0.0
        return latest, change
