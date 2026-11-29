"""Append-only Parquet recorder for 1-second streaming market snapshots."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd

from nexus.core.settings import Settings

logger = logging.getLogger(__name__)

COLUMNS = [
    "timestamp",
    "symbol",
    "mark_price",
    "index_price",
    "funding_rate",
    "bid",
    "ask",
    "bid_qty",
    "ask_qty",
    "spread_bps",
    "depth_bid_5",
    "depth_ask_5",
    "depth_imbalance",
    "buy_volume",
    "sell_volume",
    "trade_count",
    "vwap",
    "latency_ms",
    "stale",
]


class StreamRecorder:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.root = settings.resolve_path(settings.streaming.recorder_dir) / "1s"
        self.flush_seconds = settings.streaming.flush_seconds
        self._buffer: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._last_flush = time.monotonic()
        self._last_prune = 0.0
        self._rows = 0
        self._files = 0
        self._bytes = 0
        self.root.mkdir(parents=True, exist_ok=True)

    def push(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._buffer.append({column: row.get(column) for column in COLUMNS})
            self._rows += 1

    def maybe_flush(self, *, force: bool = False) -> None:
        if not force and time.monotonic() - self._last_flush < self.flush_seconds:
            return
        with self._lock:
            rows = self._buffer
            self._buffer = []
            self._last_flush = time.monotonic()
        if not rows:
            return
        try:
            self._write(rows)
        except Exception:  # pragma: no cover - disk boundary
            logger.exception("Stream recorder flush failed; dropping %d rows", len(rows))
        if time.monotonic() - self._last_prune > 3600:
            self._last_prune = time.monotonic()
            self.prune()

    def _write(self, rows: list[dict[str, Any]]) -> None:
        frame = pd.DataFrame(rows, columns=COLUMNS)
        frame["_day"] = pd.to_datetime(frame["timestamp"], utc=True).dt.strftime("%Y-%m-%d")
        for (symbol, day), group in frame.groupby(["symbol", "_day"], sort=False):
            out = group.drop(columns=["_day"]).reset_index(drop=True)
            hour = pd.to_datetime(out["timestamp"].iloc[0], utc=True).strftime("%H%M%S")
            safe_symbol = str(symbol).replace("/", "_")
            target = self.root / safe_symbol / str(day)
            target.mkdir(parents=True, exist_ok=True)
            path = target / f"{hour}-{uuid.uuid4().hex[:8]}.parquet"
            out.to_parquet(path, index=False, compression="zstd")
            with self._lock:
                self._files += 1
                self._bytes += path.stat().st_size
            logger.debug("Stream recorder wrote %s (%d rows)", path, len(out))

    def prune(self) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=self.settings.streaming.retention_days)
        removed = 0
        for path in self.root.rglob("*.parquet"):
            try:
                if datetime.fromtimestamp(path.stat().st_mtime, tz=UTC) < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        max_bytes = self.settings.streaming.max_disk_gb * 1024**3
        files = sorted(
            (path for path in self.root.rglob("*.parquet")),
            key=lambda path: path.stat().st_mtime,
        )
        total = sum(path.stat().st_size for path in files)
        for path in files:
            if total <= max_bytes:
                break
            try:
                size = path.stat().st_size
                path.unlink()
                total -= size
                removed += 1
            except OSError:
                continue
        if removed:
            logger.info("Stream recorder pruned %d files", removed)

    def stats(self) -> dict[str, Any]:
        with self._lock:
            buffered = len(self._buffer)
            rows = self._rows
            files = self._files
            bytes_written = self._bytes
        return {
            "rows": rows,
            "buffered": buffered,
            "files": files,
            "bytes": bytes_written,
            "root": str(self.root),
        }

    def close(self) -> None:
        self.maybe_flush(force=True)
