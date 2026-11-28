"""Repository helpers keep SQLAlchemy details out of the API and CLI."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from nexus.storage.models import (
    Asset,
    Candle,
    DerivativesMetric,
    MacroObservation,
    MarketSnapshot,
    OnchainMetric,
    SystemEvent,
)

logger = logging.getLogger(__name__)

CANDLE_COLUMNS = [
    "open_time",
    "close_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_volume",
    "trades",
    "source",
]


def as_utc(value: datetime | pd.Timestamp | str) -> datetime:
    """Normalise a timestamp to an aware UTC datetime."""
    if isinstance(value, str):
        parsed = pd.Timestamp(value)
        value = parsed.to_pydatetime()
    elif isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


# --------------------------------------------------------------------------- assets
def upsert_assets(session: Session, rows: Sequence[Mapping[str, Any]]) -> int:
    """Insert or update the active universe. Returns the number of rows."""
    existing = {asset.symbol: asset for asset in session.scalars(select(Asset)).all()}
    changed = 0
    for row in rows:
        symbol = str(row["symbol"])
        asset = existing.get(symbol)
        if asset is None:
            asset = Asset(symbol=symbol)
            session.add(asset)
            existing[symbol] = asset
        asset.base = str(row.get("base", symbol.split("/")[0]))
        asset.quote = str(row.get("quote", symbol.split("/")[-1]))
        asset.exchange_symbol = str(row.get("exchange_symbol", ""))
        asset.exchange = str(row.get("exchange", "binance"))
        asset.rank = int(row.get("rank", 0))
        asset.active = bool(row.get("active", True))
        asset.liquidity_status = str(row.get("liquidity_status", "unknown"))
        asset.updated_at = datetime.now(UTC)
        changed += 1
    session.flush()
    return changed


def get_assets(session: Session, *, active_only: bool = True) -> list[Asset]:
    stmt = select(Asset).order_by(Asset.rank, Asset.symbol)
    if active_only:
        stmt = stmt.where(Asset.active.is_(True))
    return list(session.scalars(stmt).all())


def get_asset(session: Session, symbol: str) -> Asset | None:
    return session.scalar(select(Asset).where(Asset.symbol == symbol))


def deactivate_missing_assets(session: Session, active_symbols: Sequence[str]) -> int:
    """Mark assets outside the current universe inactive without deleting history."""
    if not active_symbols:
        return 0
    result = session.execute(
        update(Asset).where(Asset.symbol.notin_(list(active_symbols))).values(active=False)
    )
    return int(result.rowcount or 0)


# -------------------------------------------------------------------------- candles
def replace_candles(
    session: Session,
    symbol: str,
    timeframe: str,
    frame: pd.DataFrame,
    *,
    exchange: str = "binance",
    source: str = "binance",
) -> int:
    """Replace one symbol/timeframe history with a validated dataframe."""
    missing = {"open_time", "close_time", "open", "high", "low", "close"} - set(frame.columns)
    if missing:
        raise ValueError(f"candle frame missing columns: {sorted(missing)}")
    if frame.empty:
        return 0

    clean = frame.copy()
    clean = clean.dropna(subset=["open_time", "close_time", "open", "high", "low", "close"])
    clean["volume"] = clean["volume"].fillna(0.0) if "volume" in clean else 0.0
    clean["quote_volume"] = clean["quote_volume"].fillna(0.0) if "quote_volume" in clean else 0.0
    clean["trades"] = clean["trades"].fillna(0).astype("int64") if "trades" in clean else 0

    session.execute(
        delete(Candle).where(
            Candle.exchange == exchange,
            Candle.symbol == symbol,
            Candle.timeframe == timeframe,
        )
    )

    records = [
        {
            "exchange": exchange,
            "symbol": symbol,
            "timeframe": timeframe,
            "open_time": as_utc(row.open_time),
            "close_time": as_utc(row.close_time),
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
            "volume": float(row.volume),
            "quote_volume": float(row.quote_volume),
            "trades": int(row.trades),
            "source": source,
        }
        for row in clean.itertuples(index=False)
    ]

    # SQLite has a variable limit; 500 rows x 13 columns stays well below it.
    for start in range(0, len(records), 500):
        session.execute(insert(Candle), records[start : start + 500])
    session.flush()
    logger.info("Stored %d candles for %s %s", len(records), symbol, timeframe)
    return len(records)


def upsert_candles(
    session: Session,
    symbol: str,
    timeframe: str,
    frame: pd.DataFrame,
    *,
    exchange: str = "binance",
    source: str = "binance",
) -> int:
    """Insert recent candles without deleting older history."""
    if frame.empty:
        return 0
    clean = frame.copy()
    clean = clean.dropna(subset=["open_time", "close_time", "open", "high", "low", "close"])
    if clean.empty:
        return 0
    clean["volume"] = clean["volume"].fillna(0.0) if "volume" in clean else 0.0
    clean["quote_volume"] = clean["quote_volume"].fillna(0.0) if "quote_volume" in clean else 0.0
    clean["trades"] = clean["trades"].fillna(0).astype("int64") if "trades" in clean else 0
    start = as_utc(clean["open_time"].min())
    session.execute(
        delete(Candle).where(
            Candle.exchange == exchange,
            Candle.symbol == symbol,
            Candle.timeframe == timeframe,
            Candle.open_time >= start,
        )
    )
    records = [
        {
            "exchange": exchange,
            "symbol": symbol,
            "timeframe": timeframe,
            "open_time": as_utc(row.open_time),
            "close_time": as_utc(row.close_time),
            "open": float(row.open),
            "high": float(row.high),
            "low": float(row.low),
            "close": float(row.close),
            "volume": float(row.volume),
            "quote_volume": float(row.quote_volume),
            "trades": int(row.trades),
            "source": source,
        }
        for row in clean.itertuples(index=False)
    ]
    for offset in range(0, len(records), 500):
        session.execute(insert(Candle), records[offset : offset + 500])
    session.flush()
    return len(records)


def load_candles(
    session: Session,
    symbol: str,
    timeframe: str,
    *,
    limit: int | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    """Load candles oldest-first as a typed dataframe."""
    stmt = select(
        Candle.open_time,
        Candle.close_time,
        Candle.open,
        Candle.high,
        Candle.low,
        Candle.close,
        Candle.volume,
        Candle.quote_volume,
        Candle.trades,
        Candle.source,
    ).where(
        Candle.symbol == symbol,
        Candle.timeframe == timeframe,
    )
    if start is not None:
        stmt = stmt.where(Candle.open_time >= start)
    if end is not None:
        stmt = stmt.where(Candle.open_time <= end)
    stmt = stmt.order_by(Candle.open_time.desc())
    if limit is not None:
        stmt = stmt.limit(limit)

    rows = session.execute(stmt).all()
    rows.reverse()
    if not rows:
        return pd.DataFrame(columns=CANDLE_COLUMNS)

    frame = pd.DataFrame(rows, columns=CANDLE_COLUMNS)
    frame["open_time"] = pd.to_datetime(frame["open_time"], utc=True)
    frame["close_time"] = pd.to_datetime(frame["close_time"], utc=True)
    return frame


def candle_count(session: Session, symbol: str | None = None, timeframe: str | None = None) -> int:
    stmt = select(func.count()).select_from(Candle)
    if symbol:
        stmt = stmt.where(Candle.symbol == symbol)
    if timeframe:
        stmt = stmt.where(Candle.timeframe == timeframe)
    return int(session.scalar(stmt) or 0)


def latest_candle_time(session: Session, timeframe: str | None = None) -> datetime | None:
    stmt = select(func.max(Candle.open_time))
    if timeframe:
        stmt = stmt.where(Candle.timeframe == timeframe)
    value = session.scalar(stmt)
    return as_utc(value) if value is not None else None


# ------------------------------------------------------------------------ snapshots
def add_snapshots(session: Session, rows: Iterable[Mapping[str, Any]]) -> int:
    records = [
        {
            "symbol": str(row["symbol"]),
            "bid": float(row.get("bid", 0.0)),
            "ask": float(row.get("ask", 0.0)),
            "spread_bps": float(row.get("spread_bps", 0.0)),
            "last_price": float(row.get("last_price", 0.0)),
            "quote_volume": float(row.get("quote_volume", 0.0)),
            "change_24h_pct": float(row.get("change_24h_pct", 0.0)),
            "observed_at": as_utc(row.get("observed_at", datetime.now(UTC))),
        }
        for row in rows
    ]
    if not records:
        return 0
    session.execute(insert(MarketSnapshot), records)
    session.flush()
    return len(records)


def latest_snapshots(session: Session) -> dict[str, MarketSnapshot]:
    """Return the newest snapshot per symbol using a grouped join."""
    latest_times = (
        select(
            MarketSnapshot.symbol.label("symbol"),
            func.max(MarketSnapshot.observed_at).label("max_time"),
        )
        .group_by(MarketSnapshot.symbol)
        .subquery()
    )
    rows = session.scalars(
        select(MarketSnapshot).join(
            latest_times,
            (MarketSnapshot.symbol == latest_times.c.symbol)
            & (MarketSnapshot.observed_at == latest_times.c.max_time),
        )
    ).all()
    latest: dict[str, MarketSnapshot] = {}
    for row in rows:
        latest.setdefault(row.symbol, row)
    return latest


def add_derivatives_metrics(session: Session, rows: Iterable[Mapping[str, Any]]) -> int:
    records = [
        {
            "exchange": str(row.get("exchange", "binance_futures")),
            "symbol": str(row["symbol"]),
            "funding_rate": float(row.get("funding_rate", 0.0)),
            "mark_price": float(row.get("mark_price", 0.0)),
            "open_interest": float(row.get("open_interest", 0.0)),
            "long_short_ratio": float(row.get("long_short_ratio", 0.0)),
            "taker_buy_sell_ratio": float(row.get("taker_buy_sell_ratio", 0.0)),
            "observed_at": as_utc(row.get("observed_at", datetime.now(UTC))),
        }
        for row in rows
    ]
    if not records:
        return 0
    session.execute(insert(DerivativesMetric), records)
    session.flush()
    return len(records)


def latest_derivatives(session: Session) -> dict[str, DerivativesMetric]:
    latest_times = (
        select(
            DerivativesMetric.symbol.label("symbol"),
            func.max(DerivativesMetric.observed_at).label("max_time"),
        )
        .group_by(DerivativesMetric.symbol)
        .subquery()
    )
    rows = session.scalars(
        select(DerivativesMetric).join(
            latest_times,
            (DerivativesMetric.symbol == latest_times.c.symbol)
            & (DerivativesMetric.observed_at == latest_times.c.max_time),
        )
    ).all()
    latest: dict[str, DerivativesMetric] = {}
    for row in rows:
        latest.setdefault(row.symbol, row)
    return latest


def derivatives_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(DerivativesMetric)) or 0)


def add_onchain_metrics(session: Session, rows: Iterable[Mapping[str, Any]]) -> int:
    records = [
        {
            "chain": str(row["chain"]),
            "asset": str(row["asset"]).upper(),
            "metric": str(row["metric"]),
            "value": float(row["value"]),
            "unit": str(row.get("unit", "")),
            "provider": str(row.get("provider", "")),
            "observed_at": as_utc(row.get("observed_at", datetime.now(UTC))),
        }
        for row in rows
    ]
    if not records:
        return 0
    session.execute(insert(OnchainMetric), records)
    session.flush()
    return len(records)


def latest_onchain(session: Session) -> dict[tuple[str, str], OnchainMetric]:
    latest_times = (
        select(
            OnchainMetric.asset.label("asset"),
            OnchainMetric.metric.label("metric"),
            func.max(OnchainMetric.observed_at).label("max_time"),
        )
        .group_by(OnchainMetric.asset, OnchainMetric.metric)
        .subquery()
    )
    rows = session.scalars(
        select(OnchainMetric).join(
            latest_times,
            (OnchainMetric.asset == latest_times.c.asset)
            & (OnchainMetric.metric == latest_times.c.metric)
            & (OnchainMetric.observed_at == latest_times.c.max_time),
        )
    ).all()
    latest: dict[tuple[str, str], OnchainMetric] = {}
    for row in rows:
        latest.setdefault((row.asset, row.metric), row)
    return latest


def onchain_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(OnchainMetric)) or 0)


def add_macro_observations(session: Session, rows: Iterable[Mapping[str, Any]]) -> int:
    records = [
        {
            "series_id": str(row["series_id"]),
            "name": str(row.get("name", "")),
            "value": float(row["value"]),
            "change_1d_pct": float(row.get("change_1d_pct", 0.0)),
            "unit": str(row.get("unit", "")),
            "provider": str(row.get("provider", "yahoo")),
            "observed_at": as_utc(row.get("observed_at", datetime.now(UTC))),
        }
        for row in rows
    ]
    if not records:
        return 0
    session.execute(insert(MacroObservation), records)
    session.flush()
    return len(records)


def latest_macro(session: Session) -> dict[str, MacroObservation]:
    latest_times = (
        select(
            MacroObservation.series_id.label("series_id"),
            func.max(MacroObservation.observed_at).label("max_time"),
        )
        .group_by(MacroObservation.series_id)
        .subquery()
    )
    rows = session.scalars(
        select(MacroObservation).join(
            latest_times,
            (MacroObservation.series_id == latest_times.c.series_id)
            & (MacroObservation.observed_at == latest_times.c.max_time),
        )
    ).all()
    latest: dict[str, MacroObservation] = {}
    for row in rows:
        latest.setdefault(row.series_id, row)
    return latest


def macro_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(MacroObservation)) or 0)


# --------------------------------------------------------------------------- events
def add_event(
    session: Session,
    *,
    component: str,
    message: str,
    severity: str = "info",
    event_type: str = "general",
    correlation_id: str | None = None,
) -> None:
    session.add(
        SystemEvent(
            component=component,
            severity=severity,
            event_type=event_type,
            message=message[:500],
            correlation_id=correlation_id,
            timestamp=datetime.now(UTC),
        )
    )


def recent_events(session: Session, limit: int = 50) -> list[SystemEvent]:
    return list(
        session.scalars(
            select(SystemEvent).order_by(SystemEvent.timestamp.desc()).limit(limit)
        ).all()
    )


# --------------------------------------------------------------------------- health
def health_summary(session: Session) -> dict[str, Any]:
    asset_count = int(
        session.scalar(select(func.count()).select_from(Asset).where(Asset.active.is_(True))) or 0
    )
    candle_total = 0
    by_timeframe = {}
    rows = session.execute(
        select(
            Candle.timeframe,
            func.count(),
            func.min(Candle.open_time),
            func.max(Candle.open_time),
        ).group_by(Candle.timeframe)
    ).all()
    for timeframe, count, first, last in rows:
        candle_total += int(count)
        by_timeframe[str(timeframe)] = {
            "count": int(count),
            "first": as_utc(first).isoformat() if first else None,
            "last": as_utc(last).isoformat() if last else None,
        }
    snapshots = latest_snapshots(session)
    latest_snapshot = max((snap.observed_at for snap in snapshots.values()), default=None)
    return {
        "assets": asset_count,
        "candles": candle_total,
        "by_timeframe": by_timeframe,
        "snapshots": len(snapshots),
        "latest_snapshot": as_utc(latest_snapshot) if latest_snapshot else None,
    }
