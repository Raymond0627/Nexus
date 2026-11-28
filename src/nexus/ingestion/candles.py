"""Candle ingestion, validation, Parquet export, and SQLite persistence."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from nexus.adapters.exchanges.binance import (
    BinancePublicClient,
    interval_to_timedelta,
)
from nexus.core.settings import Settings
from nexus.ingestion.universe import UniverseAsset
from nexus.storage.db import Database
from nexus.storage.repositories import add_event, get_assets, replace_candles, upsert_candles

logger = logging.getLogger(__name__)

REQUIRED_COLUMNS = {"open_time", "close_time", "open", "high", "low", "close", "volume"}


@dataclass
class CandleQuality:
    symbol: str
    timeframe: str
    rows: int
    duplicates: int
    gaps: int
    missing_bars: int
    invalid_rows: int
    first: str | None
    last: str | None
    is_fresh: bool
    issues: list[str] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return self.duplicates == 0 and self.invalid_rows == 0

    def as_dict(self) -> dict:
        payload = asdict(self)
        payload["is_clean"] = self.is_clean
        return payload


def validate_candles(
    frame: pd.DataFrame,
    symbol: str,
    timeframe: str,
    *,
    now: datetime | None = None,
    max_age_intervals: float = 2.0,
) -> CandleQuality:
    """Check uniqueness, ordering, gaps, OHLC sanity, UTC and freshness."""
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"candle frame missing columns: {sorted(missing)}")

    moment = now or datetime.now(UTC)
    issues: list[str] = []
    if frame.empty:
        return CandleQuality(
            symbol=symbol,
            timeframe=timeframe,
            rows=0,
            duplicates=0,
            gaps=0,
            missing_bars=0,
            invalid_rows=0,
            first=None,
            last=None,
            is_fresh=False,
            issues=["no candles returned"],
        )

    work = frame.copy()
    expected = interval_to_timedelta(timeframe)
    duplicates = int(work["open_time"].duplicated().sum())
    if duplicates:
        issues.append(f"{duplicates} duplicate open_time values")

    if not isinstance(work["open_time"].dtype, pd.DatetimeTZDtype):
        issues.append("open_time is not timezone-aware UTC")

    sorted_times = pd.to_datetime(work["open_time"], utc=True).sort_values()
    diffs = sorted_times.diff().dropna()
    gap_mask = diffs > expected
    gaps = int(gap_mask.sum())
    missing_bars = int(sum(max(0, int(round(delta / expected)) - 1) for delta in diffs[gap_mask]))
    if gaps:
        issues.append(f"{gaps} time gaps ({missing_bars} missing bars)")

    invalid = (
        work[["open", "high", "low", "close"]].isna().any(axis=1)
        | (work["high"] < work["low"])
        | (work["high"] < work[["open", "close"]].max(axis=1))
        | (work["low"] > work[["open", "close"]].min(axis=1))
        | (work["volume"].fillna(0) < 0)
    )
    invalid_rows = int(invalid.sum())
    if invalid_rows:
        issues.append(f"{invalid_rows} invalid OHLC/volume rows")

    last_open = pd.Timestamp(sorted_times.iloc[-1])
    last_close = work.loc[work["open_time"].idxmax(), "close_time"]
    last_close = pd.Timestamp(last_close)
    if last_close.tzinfo is None:
        last_close = last_close.tz_localize("UTC")
    age = pd.Timestamp(moment) - last_close
    is_fresh = age <= expected * max_age_intervals
    if not is_fresh:
        issues.append(f"last candle is {age} old")

    return CandleQuality(
        symbol=symbol,
        timeframe=timeframe,
        rows=len(work),
        duplicates=duplicates,
        gaps=gaps,
        missing_bars=missing_bars,
        invalid_rows=invalid_rows,
        first=last_open.isoformat()
        if len(sorted_times) == 1
        else pd.Timestamp(sorted_times.iloc[0]).isoformat(),
        last=last_open.isoformat(),
        is_fresh=is_fresh,
        issues=issues,
    )


def clean_candles(frame: pd.DataFrame) -> pd.DataFrame:
    """Drop unusable OHLC rows; keep gaps explicit rather than inventing data."""
    if frame.empty:
        return frame
    mask = (
        frame[["open", "high", "low", "close"]].notna().all(axis=1)
        & (frame["high"] >= frame["low"])
        & (frame["high"] >= frame[["open", "close"]].max(axis=1))
        & (frame["low"] <= frame[["open", "close"]].min(axis=1))
        & (frame["volume"].fillna(0) >= 0)
    )
    cleaned = frame.loc[mask].copy()
    cleaned["open_time"] = pd.to_datetime(cleaned["open_time"], utc=True)
    cleaned["close_time"] = pd.to_datetime(cleaned["close_time"], utc=True)
    return cleaned.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)


def parquet_path(settings: Settings, symbol: str, timeframe: str) -> Path:
    safe = symbol.replace("/", "_").replace(":", "_")
    return settings.parquet_dir / "candles" / safe / f"{timeframe}.parquet"


def write_candles_parquet(
    settings: Settings, symbol: str, timeframe: str, frame: pd.DataFrame
) -> Path:
    path = parquet_path(settings, symbol, timeframe)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    frame.to_parquet(tmp, index=False, compression="zstd")
    tmp.replace(path)
    return path


def download_asset_candles(
    client: BinancePublicClient,
    settings: Settings,
    database: Database,
    asset: UniverseAsset,
    timeframes: Sequence[str],
    *,
    days: int,
) -> list[CandleQuality]:
    """Download, validate, store and export all requested timeframes for one asset."""
    end = datetime.now(UTC)
    start = end - timedelta(days=days)
    reports: list[CandleQuality] = []

    for timeframe in timeframes:
        logger.info("Downloading %s %s (%d days)", asset.symbol, timeframe, days)
        raw = client.download_klines(asset.binance_symbol, timeframe, start, end)
        quality = validate_candles(raw, asset.symbol, timeframe)
        cleaned = clean_candles(raw)
        if cleaned.empty:
            logger.warning("No usable candles for %s %s", asset.symbol, timeframe)
            reports.append(quality)
            continue

        path = write_candles_parquet(settings, asset.symbol, timeframe, cleaned)
        with database.session() as session:
            replace_candles(session, asset.symbol, timeframe, cleaned)
            if quality.issues:
                add_event(
                    session,
                    component="market_data",
                    severity="warning" if quality.gaps or not quality.is_fresh else "info",
                    event_type="data_quality",
                    message=f"{asset.symbol} {timeframe}: " + "; ".join(quality.issues),
                )
        logger.info(
            "Stored %s %s: %d rows -> %s (%s)",
            asset.symbol,
            timeframe,
            len(cleaned),
            path,
            "clean" if quality.is_clean else "flags",
        )
        reports.append(quality)

    return reports


def load_parquet_candles(settings: Settings, symbol: str, timeframe: str) -> pd.DataFrame:
    path = parquet_path(settings, symbol, timeframe)
    if not path.exists():
        return pd.DataFrame()
    return pd.read_parquet(path)


def download_universe_candles(
    client: BinancePublicClient,
    settings: Settings,
    database: Database,
    universe: Iterable[UniverseAsset],
    *,
    days: int,
    timeframes: Sequence[str] | None = None,
) -> list[CandleQuality]:
    reports: list[CandleQuality] = []
    for asset in universe:
        reports.extend(
            download_asset_candles(
                client,
                settings,
                database,
                asset,
                timeframes or settings.analysis.timeframes,
                days=days,
            )
        )
    return reports


def refresh_recent_candles(
    settings: Settings,
    database: Database,
    *,
    timeframe: str = "1m",
    limit: int = 4,
    symbols: set[str] | None = None,
) -> dict[str, int]:
    """Fetch and upsert the newest candles without replacing full history."""
    end = datetime.now(UTC)
    start = end - interval_to_timedelta(timeframe) * (limit + 2)
    updated = 0
    failed = 0
    with BinancePublicClient(
        settings.providers.binance_base_url,
        timeout=settings.providers.request_timeout_seconds,
        max_retries=settings.providers.max_retries,
        min_interval_seconds=settings.providers.min_request_interval_seconds,
    ) as client:
        with database.session() as session:
            assets = get_assets(session)
        if symbols:
            assets = [asset for asset in assets if asset.symbol in symbols]
        for asset in assets:
            try:
                raw = client.download_klines(asset.exchange_symbol, timeframe, start, end)
                cleaned = clean_candles(raw)
                if cleaned.empty:
                    continue
                with database.session() as session:
                    updated += upsert_candles(session, asset.symbol, timeframe, cleaned)
            except Exception as exc:  # pragma: no cover - network/provider boundary
                failed += 1
                logger.warning(
                    "Recent candle refresh failed for %s %s: %s",
                    asset.symbol,
                    timeframe,
                    exc,
                )
    return {"updated": updated, "failed": failed, "assets": len(assets)}
