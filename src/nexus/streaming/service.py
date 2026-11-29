"""Binance USD-M websocket ingest with 1-second snapshots and health metrics."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import websockets

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.core.settings import Settings
from nexus.intelligence.microstructure import compute_microstructure
from nexus.streaming.recorder import StreamRecorder

logger = logging.getLogger(__name__)


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round((len(ordered) - 1) * fraction))))
    return ordered[index]


def _event_time(payload: dict[str, Any], *keys: str) -> datetime | None:
    for key in keys:
        value = payload.get(key)
        if value is None:
            continue
        try:
            return datetime.fromtimestamp(float(value) / 1000.0, tz=UTC)
        except (TypeError, ValueError, OSError):
            continue
    return None


@dataclass
class SymbolState:
    symbol: str
    exchange_symbol: str
    mark_price: float = 0.0
    index_price: float = 0.0
    funding_rate: float = 0.0
    next_funding_time: datetime | None = None
    bid: float = 0.0
    ask: float = 0.0
    bid_qty: float = 0.0
    ask_qty: float = 0.0
    depth_bid: list[tuple[float, float]] = field(default_factory=list)
    depth_ask: list[tuple[float, float]] = field(default_factory=list)
    buy_volume: float = 0.0
    sell_volume: float = 0.0
    trade_count: int = 0
    vwap_numerator: float = 0.0
    vwap_denominator: float = 0.0
    last_message_at: datetime | None = None
    last_latency_ms: float | None = None


class StreamingService:
    """Thread-backed websocket consumer.

    The service keeps a per-symbol live snapshot, records one row per second to
    Parquet, and exposes connection/staleness/latency metrics to the API.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        feed: FuturesMarkFeed | None = None,
    ) -> None:
        self.settings = settings
        self.feed = feed
        self.recorder = StreamRecorder(settings) if settings.streaming.recorder_enabled else None
        self._by_exchange = {
            symbol.replace("/", "").upper(): symbol.upper() for symbol in settings.streaming.symbols
        }
        self._symbols = [symbol.upper() for symbol in settings.streaming.symbols]
        self._states = {
            symbol: SymbolState(
                symbol=symbol,
                exchange_symbol=symbol.replace("/", "").upper(),
            )
            for symbol in self._symbols
        }
        self._latencies: deque[float] = deque(maxlen=settings.streaming.latency_window)
        self._snapshot_history: dict[str, deque[dict[str, Any]]] = {
            symbol: deque(maxlen=120) for symbol in self._symbols
        }
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._connections: dict[str, bool] = {"futures": False, "spot": False}
        self._connected_since: datetime | None = None
        self._last_message_at: datetime | None = None
        self._last_error: str | None = None
        self._messages = 0
        self._snapshots = 0

    @property
    def url(self) -> str:
        streams = [
            f"{symbol.replace('/', '').lower()}@{stream}"
            for symbol in self.settings.streaming.symbols
            for stream in self.settings.streaming.streams
        ]
        separator = "&" if "?" in self.settings.streaming.base_url else "?"
        return f"{self.settings.streaming.base_url}{separator}streams={'/'.join(streams)}"

    @property
    def spot_url(self) -> str:
        streams = [
            f"{symbol.replace('/', '').lower()}@{stream}"
            for symbol in self.settings.streaming.symbols
            for stream in self.settings.streaming.spot_streams
        ]
        separator = "&" if "?" in self.settings.streaming.spot_base_url else "?"
        return f"{self.settings.streaming.spot_base_url}{separator}streams={'/'.join(streams)}"

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @property
    def connected(self) -> bool:
        with self._lock:
            return any(self._connections.values())

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._thread_main,
            name="nexus-streaming-ingest",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
            self._thread = None
        if self.recorder is not None:
            self.recorder.close()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._main())
        except Exception:  # pragma: no cover - event-loop boundary
            logger.exception("Streaming service stopped unexpectedly")

    async def _main(self) -> None:
        tasks = [asyncio.create_task(self._connection_loop(self.url, "futures"))]
        if self.settings.streaming.spot_enabled:
            tasks.append(asyncio.create_task(self._connection_loop(self.spot_url, "spot")))
        snapshot_task = asyncio.create_task(self._snapshot_loop())
        try:
            await asyncio.gather(*tasks)
        finally:
            snapshot_task.cancel()
            try:
                await snapshot_task
            except asyncio.CancelledError:
                pass

    async def _connection_loop(self, url: str, label: str) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    max_queue=2048,
                    open_timeout=15,
                ) as websocket:
                    with self._lock:
                        self._connections[label] = True
                        self._connected_since = datetime.now(UTC)
                        self._last_error = None
                    logger.info("Streaming %s websocket connected", label)
                    async for raw in websocket:
                        if self._stop.is_set():
                            break
                        self._handle_raw(raw)
                    backoff = 1.0
            except asyncio.CancelledError:
                return
            except Exception as exc:  # pragma: no cover - network boundary
                self._last_error = f"{label}: {str(exc)[:280]}"
                logger.warning("Streaming %s websocket error: %s", label, exc)
            finally:
                with self._lock:
                    self._connections[label] = False
            if self._stop.is_set():
                return
            await asyncio.sleep(backoff)
            backoff = min(30.0, backoff * 2.0)

    async def _snapshot_loop(self) -> None:
        interval = max(0.5, float(self.settings.streaming.snapshot_seconds))
        while not self._stop.is_set():
            await asyncio.sleep(interval)
            rows = self.snapshot_rows()
            if self.recorder is not None:
                for row in rows:
                    self.recorder.push(row)
                self.recorder.maybe_flush()
            if rows:
                with self._lock:
                    for row in rows:
                        history = self._snapshot_history.get(row["symbol"])
                        if history is not None:
                            history.append(row)
            with self._lock:
                self._snapshots += 1

    def _handle_raw(self, raw: str | bytes) -> None:
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            return
        stream = str(payload.get("stream", ""))
        data = payload.get("data")
        if not stream or not isinstance(data, dict):
            return
        exchange_symbol, _, kind = stream.partition("@")
        symbol = self._by_exchange.get(exchange_symbol.upper())
        if symbol is None:
            return
        now = datetime.now(UTC)
        with self._lock:
            state = self._states.get(symbol)
            if state is None:
                return
            state.last_message_at = now
            self._last_message_at = now
            self._messages += 1
            event = _event_time(data, "E", "T")
            latency = (
                max(0.0, (now - event).total_seconds() * 1000.0) if event is not None else None
            )
            if latency is not None:
                state.last_latency_ms = latency
                self._latencies.append(latency)
            if kind.startswith("markPrice"):
                state.mark_price = float(data.get("p", 0.0) or 0.0)
                state.index_price = float(data.get("i", state.mark_price) or state.mark_price)
                state.funding_rate = float(data.get("r", 0.0) or 0.0)
                next_ms = data.get("T")
                state.next_funding_time = (
                    datetime.fromtimestamp(float(next_ms) / 1000.0, tz=UTC) if next_ms else None
                )
                if self.feed is not None:
                    self.feed.ingest_quote(
                        symbol=symbol,
                        mark_price=state.mark_price,
                        index_price=state.index_price,
                        funding_rate=state.funding_rate,
                        next_funding_time=state.next_funding_time,
                        updated_at=now,
                    )
            elif kind.startswith("bookTicker"):
                state.bid = float(data.get("b", 0.0) or 0.0)
                state.ask = float(data.get("a", 0.0) or 0.0)
                state.bid_qty = float(data.get("B", 0.0) or 0.0)
                state.ask_qty = float(data.get("A", 0.0) or 0.0)
            elif kind.startswith("aggTrade"):
                price = float(data.get("p", 0.0) or 0.0)
                quantity = float(data.get("q", 0.0) or 0.0)
                if price > 0 and quantity > 0:
                    if bool(data.get("m")):
                        state.sell_volume += quantity
                    else:
                        state.buy_volume += quantity
                    state.trade_count += 1
                    state.vwap_numerator += price * quantity
                    state.vwap_denominator += quantity
            elif kind.startswith("depth"):
                state.depth_bid = [
                    (float(row[0]), float(row[1]))
                    for row in data.get("b", [])[:5]
                    if isinstance(row, list) and len(row) >= 2
                ]
                state.depth_ask = [
                    (float(row[0]), float(row[1]))
                    for row in data.get("a", [])[:5]
                    if isinstance(row, list) and len(row) >= 2
                ]

    def snapshot_rows(self, now: datetime | None = None) -> list[dict[str, Any]]:
        stamp = now or datetime.now(UTC)
        rows: list[dict[str, Any]] = []
        with self._lock:
            for state in self._states.values():
                if state.last_message_at is None:
                    continue
                stale = (
                    stamp - state.last_message_at
                ).total_seconds() > self.settings.streaming.stale_after_seconds
                if self.feed is not None:
                    feed_quote = self.feed.quote(state.symbol)
                    if feed_quote is not None:
                        state.mark_price = feed_quote.mark_price
                        state.index_price = feed_quote.index_price
                        state.funding_rate = feed_quote.funding_rate
                        state.next_funding_time = feed_quote.next_funding_time
                mid = (state.bid + state.ask) / 2.0 if state.bid > 0 and state.ask > 0 else 0.0
                spread_bps = ((state.ask - state.bid) / mid * 10_000.0) if mid > 0 else 0.0
                bid_total = sum(price * qty for price, qty in state.depth_bid)
                ask_total = sum(price * qty for price, qty in state.depth_ask)
                depth_total = bid_total + ask_total
                depth_imbalance = (bid_total - ask_total) / depth_total if depth_total > 0 else 0.0
                vwap = (
                    state.vwap_numerator / state.vwap_denominator
                    if state.vwap_denominator > 0
                    else 0.0
                )
                rows.append(
                    {
                        "timestamp": stamp.isoformat(),
                        "symbol": state.symbol,
                        "mark_price": state.mark_price,
                        "index_price": state.index_price,
                        "funding_rate": state.funding_rate,
                        "bid": state.bid,
                        "ask": state.ask,
                        "bid_qty": state.bid_qty,
                        "ask_qty": state.ask_qty,
                        "spread_bps": spread_bps,
                        "depth_bid_5": bid_total,
                        "depth_ask_5": ask_total,
                        "depth_imbalance": depth_imbalance,
                        "buy_volume": state.buy_volume,
                        "sell_volume": state.sell_volume,
                        "trade_count": state.trade_count,
                        "vwap": vwap,
                        "latency_ms": state.last_latency_ms,
                        "stale": stale,
                    }
                )
                state.buy_volume = 0.0
                state.sell_volume = 0.0
                state.trade_count = 0
                state.vwap_numerator = 0.0
                state.vwap_denominator = 0.0
        return rows

    def microstructure(self, symbol: str) -> dict[str, Any]:
        with self._lock:
            rows = list(self._snapshot_history.get(symbol.upper(), ()))
        return compute_microstructure(rows)

    def status(self) -> dict[str, Any]:
        with self._lock:
            latencies = list(self._latencies)
            states = list(self._states.values())
            connections = dict(self._connections)
            connected = any(connections.values())
            connected_since = self._connected_since
            last_message = self._last_message_at
            last_error = self._last_error
            messages = self._messages
            snapshots = self._snapshots
            stale_symbols = [
                state.symbol
                for state in states
                if state.last_message_at is not None
                and (datetime.now(UTC) - state.last_message_at).total_seconds()
                > self.settings.streaming.stale_after_seconds
            ]
        return {
            "enabled": self.settings.streaming.enabled,
            "running": self.running,
            "connected": connected,
            "futures_connected": connections.get("futures", False),
            "spot_connected": connections.get("spot", False),
            "connections": connections,
            "connected_since": connected_since.isoformat() if connected_since else None,
            "last_message_at": last_message.isoformat() if last_message else None,
            "last_error": last_error,
            "messages": messages,
            "snapshots": snapshots,
            "symbols": self._symbols,
            "streams": self.settings.streaming.streams,
            "spot_streams": self.settings.streaming.spot_streams,
            "stale_symbols": stale_symbols,
            "latency_ms": {
                "p50": percentile(latencies, 0.50),
                "p95": percentile(latencies, 0.95),
                "p99": percentile(latencies, 0.99),
                "samples": len(latencies),
            },
            "recorder": self.recorder.stats() if self.recorder is not None else None,
        }
