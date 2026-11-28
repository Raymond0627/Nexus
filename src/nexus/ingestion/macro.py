"""Refresh free macro proxies (DXY, S&P 500, US 10Y)."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from nexus.adapters.macro.yahoo_finance import YahooFinanceClient
from nexus.core.settings import Settings
from nexus.storage.db import Database
from nexus.storage.repositories import add_event, add_macro_observations

logger = logging.getLogger(__name__)


def refresh_macro(
    settings: Settings,
    database: Database,
    *,
    client: YahooFinanceClient | None = None,
) -> dict[str, int]:
    owns_client = client is None
    if client is None:
        client = YahooFinanceClient(
            settings.macro.yahoo_base_url,
            timeout=settings.providers.request_timeout_seconds,
        )
    rows = []
    missing = 0
    now = datetime.now(UTC)
    for series in settings.macro.series:
        result = client.latest(series.symbol)
        if result is None:
            missing += 1
            continue
        value, change = result
        rows.append(
            {
                "series_id": series.series_id,
                "name": series.name,
                "value": value,
                "change_1d_pct": change,
                "unit": series.unit,
                "provider": "yahoo",
                "observed_at": now,
            }
        )
    if owns_client:
        client.close()
    with database.session() as session:
        add_macro_observations(session, rows)
        add_event(
            session,
            component="macro",
            event_type="refresh",
            message=f"Macro: {len(rows)} series, {missing} missing",
        )
    logger.info("Macro refresh: %d series, %d missing", len(rows), missing)
    return {"series": len(rows), "missing": missing}
