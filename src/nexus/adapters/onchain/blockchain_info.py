"""Free Bitcoin on-chain charts from blockchain.info (no API key)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class BlockchainInfoClient:
    def __init__(
        self,
        base_url: str = "https://api.blockchain.info/charts",
        *,
        timeout: float = 25.0,
        timespan: str = "30days",
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timespan = timespan
        self._client = client or httpx.Client(
            base_url=self.base_url,
            timeout=timeout,
            headers={"User-Agent": "NEXUS-Crypto-AI/0.1 (free public on-chain data)"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> BlockchainInfoClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def chart(self, name: str) -> dict[str, Any] | None:
        try:
            response = self._client.get(
                f"/{name}", params={"timespan": self.timespan, "format": "json"}
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("blockchain.info %s failed: %s", name, exc)
            return None
        return payload if isinstance(payload, dict) else None

    def latest_metrics(self) -> list[dict[str, Any]]:
        metrics = [
            ("n-transactions", "transactions", "tx/day", 1.0),
            ("mempool-size", "mempool_size", "bytes", 1.0),
            ("hash-rate", "hash_rate", "TH/s", 1e-12),
            ("estimated-transaction-volume-usd", "tx_volume_usd", "USD", 1.0),
        ]
        now = datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        for chart_name, metric_name, unit, scale in metrics:
            payload = self.chart(chart_name)
            values = payload.get("values", []) if payload else []
            if not values:
                continue
            try:
                latest = values[-1]
                rows.append(
                    {
                        "chain": "bitcoin",
                        "asset": "BTC",
                        "metric": metric_name,
                        "value": float(latest["y"]) * scale,
                        "unit": unit,
                        "provider": "blockchain.info",
                        "observed_at": now,
                    }
                )
            except (KeyError, TypeError, ValueError):
                continue
        return rows
