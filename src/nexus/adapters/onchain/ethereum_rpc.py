"""Free Ethereum JSON-RPC metrics via a public node (no API key)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


class EthereumRPCClient:
    def __init__(
        self,
        url: str = "https://ethereum-rpc.publicnode.com",
        *,
        timeout: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.url = url
        self._client = client or httpx.Client(
            timeout=timeout,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "NEXUS-Crypto-AI/0.1 (free public RPC)",
            },
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> EthereumRPCClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _call(self, method: str, params: list[Any]) -> Any:
        response = self._client.post(
            self.url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        )
        response.raise_for_status()
        payload = response.json()
        if "error" in payload:
            raise RuntimeError(payload["error"])
        return payload.get("result")

    def latest_metrics(self) -> list[dict[str, Any]]:
        try:
            block_number = int(str(self._call("eth_blockNumber", [])), 16)
            block = self._call("eth_getBlockByNumber", [hex(block_number), False])
        except Exception as exc:
            logger.warning("Ethereum RPC failed: %s", exc)
            return []
        if not isinstance(block, dict):
            return []
        now = datetime.now(UTC)
        gas_used = int(str(block.get("gasUsed", "0x0")), 16)
        base_fee = block.get("baseFeePerGas")
        base_fee_gwei = int(str(base_fee), 16) / 1e9 if base_fee else 0.0
        transactions = len(block.get("transactions", []))
        return [
            {
                "chain": "ethereum",
                "asset": "ETH",
                "metric": "block_number",
                "value": float(block_number),
                "unit": "block",
                "provider": "publicnode",
                "observed_at": now,
            },
            {
                "chain": "ethereum",
                "asset": "ETH",
                "metric": "block_transactions",
                "value": float(transactions),
                "unit": "tx/block",
                "provider": "publicnode",
                "observed_at": now,
            },
            {
                "chain": "ethereum",
                "asset": "ETH",
                "metric": "block_gas_used",
                "value": float(gas_used),
                "unit": "gas",
                "provider": "publicnode",
                "observed_at": now,
            },
            {
                "chain": "ethereum",
                "asset": "ETH",
                "metric": "base_fee_gwei",
                "value": base_fee_gwei,
                "unit": "gwei",
                "provider": "publicnode",
                "observed_at": now,
            },
        ]
