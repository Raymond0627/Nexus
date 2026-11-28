"""CoinGecko public coin-list adapter (free, no API key).

Used only to keep the Binance universe crypto-native. Binance also lists
tokenized stocks with USDT pairs; those bases are not in CoinGecko's coin list
and are excluded when the list is available.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

CACHE_VERSION = 2


class CoinGeckoClient:
    def __init__(
        self,
        *,
        base_url: str = "https://api.coingecko.com/api/v3",
        timeout: float = 25.0,
        cache_path: Path | None = None,
        cache_hours: float = 24.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.cache_path = cache_path
        self.cache_hours = cache_hours
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "NEXUS-Crypto-AI/0.1 (free CoinGecko list)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> CoinGeckoClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _read_cache(self) -> set[str] | None:
        if self.cache_path is None or not self.cache_path.exists():
            return None
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if payload.get("version") != CACHE_VERSION:
                return None
            fetched_at = datetime.fromisoformat(payload["fetched_at"])
            if fetched_at.tzinfo is None:
                fetched_at = fetched_at.replace(tzinfo=UTC)
            if datetime.now(UTC) - fetched_at > timedelta(hours=self.cache_hours):
                return None
            return {str(symbol).lower() for symbol in payload["symbols"]}
        except (OSError, ValueError, KeyError):
            return None

    def _write_cache(self, symbols: set[str]) -> None:
        if self.cache_path is None:
            return
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(
            json.dumps(
                {
                    "version": CACHE_VERSION,
                    "fetched_at": datetime.now(UTC).isoformat(),
                    "symbols": sorted(symbols),
                }
            ),
            encoding="utf-8",
        )

    def coin_symbols(self) -> set[str]:
        cached = self._read_cache()
        if cached is not None:
            return cached
        try:
            response = self._client.get("/coins/list", params={"include_platform": "false"})
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("CoinGecko list unavailable: %s", exc)
            return set()
        if not isinstance(payload, list):
            return set()
        symbols = {
            str(item.get("symbol", "")).lower()
            for item in payload
            if isinstance(item, dict)
            and item.get("symbol")
            and "tokenized" not in str(item.get("name", "")).lower()
            and "bstock" not in str(item.get("name", "")).lower()
            and "bstock" not in str(item.get("id", "")).lower()
        }
        if symbols:
            self._write_cache(symbols)
        return symbols
