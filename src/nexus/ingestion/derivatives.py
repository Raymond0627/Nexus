"""Refresh Binance public futures metrics for the active universe."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from nexus.adapters.derivatives.binance_futures import BinanceFuturesClient
from nexus.core.settings import Settings
from nexus.storage.db import Database
from nexus.storage.repositories import add_derivatives_metrics, add_event, get_assets

logger = logging.getLogger(__name__)


def refresh_derivatives(
    settings: Settings,
    database: Database,
    *,
    client: BinanceFuturesClient | None = None,
) -> dict[str, int]:
    owns_client = client is None
    if client is None:
        client = BinanceFuturesClient(
            timeout=settings.providers.request_timeout_seconds,
            max_retries=settings.providers.max_retries,
            min_interval_seconds=settings.providers.min_request_interval_seconds,
        )
    with database.session() as session:
        assets = get_assets(session)

    rows = []
    missing = 0
    now = datetime.now(UTC)
    for asset in assets:
        metrics = client.fetch_metrics(asset.exchange_symbol)
        if metrics is None:
            missing += 1
            continue
        rows.append({"symbol": asset.symbol, "observed_at": now, **metrics})

    with database.session() as session:
        add_derivatives_metrics(session, rows)
        add_event(
            session,
            component="derivatives",
            event_type="refresh",
            message=f"Derivatives: {len(rows)} covered, {missing} without futures",
        )
    if owns_client:
        client.close()
    logger.info("Derivatives refresh: %d covered, %d missing", len(rows), missing)
    return {"covered": len(rows), "missing": missing, "assets": len(assets)}
