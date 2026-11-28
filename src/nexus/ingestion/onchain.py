"""Refresh free BTC/ETH on-chain metrics."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from nexus.adapters.onchain.blockchain_info import BlockchainInfoClient
from nexus.adapters.onchain.ethereum_rpc import EthereumRPCClient
from nexus.core.settings import Settings
from nexus.storage.db import Database
from nexus.storage.repositories import add_event, add_onchain_metrics

logger = logging.getLogger(__name__)


def refresh_onchain(
    settings: Settings,
    database: Database,
    *,
    btc_client: BlockchainInfoClient | None = None,
    eth_client: EthereumRPCClient | None = None,
) -> dict[str, int]:
    owns_btc = btc_client is None
    if btc_client is None:
        btc_client = BlockchainInfoClient()
    if eth_client is None:
        eth_client = EthereumRPCClient()

    btc_rows = btc_client.latest_metrics()
    eth_rows = eth_client.latest_metrics()
    if owns_btc:
        btc_client.close()
    eth_client.close()

    rows = btc_rows + eth_rows
    with database.session() as session:
        add_onchain_metrics(session, rows)
        add_event(
            session,
            component="onchain",
            event_type="refresh",
            message=f"On-chain: {len(btc_rows)} BTC metrics, {len(eth_rows)} ETH metrics",
        )
    logger.info(
        "On-chain refresh: %d BTC, %d ETH",
        len(btc_rows),
        len(eth_rows),
    )
    return {
        "btc_metrics": len(btc_rows),
        "eth_metrics": len(eth_rows),
        "observed_at": datetime.now(UTC).isoformat(),
    }
