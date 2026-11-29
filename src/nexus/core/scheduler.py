"""Periodic market snapshot refresh.

Only lightweight ticker refreshes run here. Historical candle downloads remain
explicit CLI operations so a scheduler cannot silently cause heavy API usage.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import select

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.adapters.exchanges.binance import BinancePublicClient
from nexus.ai.router import NewsAIAnalyzer
from nexus.core.settings import Settings
from nexus.execution import bots as bot_engine
from nexus.execution import futures_paper
from nexus.execution.brackets import unprotected_counts
from nexus.execution.paper import check_stops, record_portfolio_snapshot
from nexus.ingestion.candles import refresh_recent_candles
from nexus.ingestion.derivatives import refresh_derivatives
from nexus.ingestion.macro import refresh_macro
from nexus.ingestion.news import run_news_cycle
from nexus.ingestion.onchain import refresh_onchain
from nexus.storage.db import Database
from nexus.storage.models import BotAccount
from nexus.storage.repositories import add_event, add_snapshots, get_assets

logger = logging.getLogger(__name__)


def _number(value, default: float = 0.0) -> float:  # noqa: ANN001
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class MarketScheduler:
    def __init__(
        self,
        settings: Settings,
        database: Database,
        *,
        futures_marks: FuturesMarkFeed | None = None,
        streaming: object | None = None,
    ) -> None:
        self.settings = settings
        self.database = database
        self.futures_marks = futures_marks
        self.streaming = streaming
        self.scheduler = BackgroundScheduler(timezone="UTC")
        self._started = False
        self._news_analyzer: NewsAIAnalyzer | None = None

    @property
    def running(self) -> bool:
        return self._started and self.scheduler.running

    def start(self) -> None:
        if self._started:
            return
        self.scheduler.add_job(
            self.refresh_snapshots,
            trigger="interval",
            minutes=self.settings.analysis.scheduled_interval_minutes,
            id="refresh_market_snapshots",
            replace_existing=True,
            next_run_time=datetime.now(UTC),
            max_instances=1,
            coalesce=True,
        )
        if self.settings.news.enabled:
            self.scheduler.add_job(
                self.refresh_news,
                trigger="interval",
                minutes=self.settings.news.poll_interval_minutes,
                id="refresh_news",
                replace_existing=True,
                next_run_time=datetime.now(UTC),
                max_instances=1,
                coalesce=True,
            )
        self.scheduler.add_job(
            self.refresh_derivatives,
            trigger="interval",
            minutes=self.settings.analysis.scheduled_interval_minutes,
            id="refresh_derivatives",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=10),
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self.refresh_onchain,
            trigger="interval",
            minutes=max(30, self.settings.analysis.scheduled_interval_minutes),
            id="refresh_onchain",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=20),
            max_instances=1,
            coalesce=True,
        )
        if self.settings.macro.enabled:
            self.scheduler.add_job(
                self.refresh_macro,
                trigger="interval",
                minutes=self.settings.macro.poll_interval_minutes,
                id="refresh_macro",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=30),
                max_instances=1,
                coalesce=True,
            )
        self.scheduler.add_job(
            self.maintain_paper_portfolio,
            trigger="interval",
            minutes=5,
            id="maintain_paper_portfolio",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=45),
            max_instances=1,
            coalesce=True,
        )
        if self.settings.futures.enabled:
            self.scheduler.add_job(
                self.check_futures_stops,
                trigger="interval",
                seconds=max(5, min(30, self.settings.futures.mark_refresh_seconds * 2)),
                id="check_futures_stops",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=8),
                max_instances=1,
                coalesce=True,
            )
            self.scheduler.add_job(
                self.snapshot_futures_portfolio,
                trigger="interval",
                minutes=1,
                id="snapshot_futures_portfolio",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=20),
                max_instances=1,
                coalesce=True,
            )
            self.scheduler.add_job(
                self.refresh_futures_candles,
                trigger="interval",
                seconds=30,
                id="refresh_futures_candles",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=12),
                max_instances=1,
                coalesce=True,
            )
        if self.settings.bots.enabled:
            self.scheduler.add_job(
                self.run_bot_traders,
                trigger="interval",
                seconds=15,
                id="run_bot_traders",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=7),
                max_instances=1,
                coalesce=True,
            )
            self.scheduler.add_job(
                self.run_tick_bot_traders,
                trigger="interval",
                seconds=1,
                id="run_tick_bot_traders",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=8),
                max_instances=1,
                coalesce=True,
            )
            self.scheduler.add_job(
                self.refresh_bot_timeframes,
                trigger="interval",
                seconds=120,
                id="refresh_bot_timeframes",
                replace_existing=True,
                next_run_time=datetime.now(UTC) + timedelta(seconds=20),
                max_instances=1,
                coalesce=True,
            )
        self.scheduler.add_job(
            self.audit_brackets,
            trigger="interval",
            seconds=300,
            id="audit_brackets",
            replace_existing=True,
            next_run_time=datetime.now(UTC) + timedelta(seconds=30),
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.start()
        self._started = True
        logger.info(
            "Scheduler started (snapshots every %s min, news every %s min)",
            self.settings.analysis.scheduled_interval_minutes,
            self.settings.news.poll_interval_minutes,
        )

    def shutdown(self) -> None:
        if self._started:
            self.scheduler.shutdown(wait=False)
            self._started = False

    def refresh_snapshots(self) -> int:
        """Fetch public tickers and append snapshots for active assets."""
        try:
            with BinancePublicClient(
                self.settings.providers.binance_base_url,
                timeout=self.settings.providers.request_timeout_seconds,
                max_retries=self.settings.providers.max_retries,
                min_interval_seconds=self.settings.providers.min_request_interval_seconds,
            ) as client:
                tickers = client.ticker_24h()
        except Exception as exc:  # pragma: no cover - network path
            logger.warning("Snapshot refresh failed: %s", exc)
            with self.database.session() as session:
                add_event(
                    session,
                    component="market_data",
                    severity="error",
                    event_type="provider_error",
                    message=f"Ticker refresh failed: {exc}",
                )
            return 0

        ticker_map = {str(item.get("symbol", "")): item for item in tickers}
        observed_at = datetime.now(UTC)
        rows = []
        with self.database.session() as session:
            for asset in get_assets(session):
                ticker = ticker_map.get(asset.exchange_symbol)
                if not ticker:
                    continue
                bid = _number(ticker.get("bidPrice"))
                ask = _number(ticker.get("askPrice"))
                last = _number(ticker.get("lastPrice"))
                mid = (bid + ask) / 2 if bid > 0 and ask > 0 else 0.0
                rows.append(
                    {
                        "symbol": asset.symbol,
                        "bid": bid,
                        "ask": ask,
                        "spread_bps": ((ask - bid) / mid * 10_000) if mid else 0.0,
                        "last_price": last,
                        "quote_volume": _number(ticker.get("quoteVolume")),
                        "change_24h_pct": _number(ticker.get("priceChangePercent")),
                        "observed_at": observed_at,
                    }
                )
            add_snapshots(session, rows)
        logger.info("Updated %d market snapshots", len(rows))
        return len(rows)

    def refresh_news(self) -> dict[str, int]:
        """Fetch free RSS feeds and store classified events."""
        try:
            if self._news_analyzer is None and self.settings.ai.enabled:
                self._news_analyzer = NewsAIAnalyzer(self.settings, self.database)
            analyzer = (
                self._news_analyzer if self._news_analyzer and self._news_analyzer.enabled else None
            )
            stats = run_news_cycle(self.settings, self.database, ai_analyzer=analyzer)
            logger.info("News refresh complete: %s", stats)
            return stats
        except Exception as exc:  # pragma: no cover - network/scheduler boundary
            logger.exception("News refresh failed")
            with self.database.session() as session:
                add_event(
                    session,
                    component="news",
                    severity="error",
                    event_type="cycle_error",
                    message=f"News refresh failed: {exc}",
                )
            return {"fetched": 0, "inserted": 0, "duplicates": 0}

    def refresh_derivatives(self) -> dict[str, int]:
        """Refresh public funding/OI/positioning metrics."""
        try:
            stats = refresh_derivatives(self.settings, self.database)
            logger.info("Derivatives refresh complete: %s", stats)
            return stats
        except Exception as exc:  # pragma: no cover - network/scheduler boundary
            logger.exception("Derivatives refresh failed")
            with self.database.session() as session:
                add_event(
                    session,
                    component="derivatives",
                    severity="error",
                    event_type="refresh_error",
                    message=f"Derivatives refresh failed: {exc}",
                )
            return {"covered": 0, "missing": 0, "assets": 0}

    def refresh_onchain(self) -> dict[str, int]:
        """Refresh free BTC/ETH on-chain metrics."""
        try:
            stats = refresh_onchain(self.settings, self.database)
            logger.info("On-chain refresh complete: %s", stats)
            return stats
        except Exception as exc:  # pragma: no cover - network/scheduler boundary
            logger.exception("On-chain refresh failed")
            with self.database.session() as session:
                add_event(
                    session,
                    component="onchain",
                    severity="error",
                    event_type="refresh_error",
                    message=f"On-chain refresh failed: {exc}",
                )
            return {"btc_metrics": 0, "eth_metrics": 0}

    def refresh_macro(self) -> dict[str, int]:
        """Refresh free macro proxies."""
        try:
            stats = refresh_macro(self.settings, self.database)
            logger.info("Macro refresh complete: %s", stats)
            return stats
        except Exception as exc:  # pragma: no cover - network/scheduler boundary
            logger.exception("Macro refresh failed")
            with self.database.session() as session:
                add_event(
                    session,
                    component="macro",
                    severity="error",
                    event_type="refresh_error",
                    message=f"Macro refresh failed: {exc}",
                )
            return {"series": 0, "missing": 0}

    def maintain_paper_portfolio(self) -> dict[str, float]:
        """Check paper stops and persist an equity point every few minutes."""
        with self.database.session() as session:
            stopped = check_stops(session, self.settings)
            state = record_portfolio_snapshot(session, self.settings)
            if stopped:
                add_event(
                    session,
                    component="paper_execution",
                    event_type="stop_filled",
                    message=f"{stopped} paper position(s) closed by stop",
                )
        return {"stopped": float(stopped), **state}

    def check_futures_stops(self) -> int:
        """Evaluate paper-futures stops, take-profits, and liquidations."""
        with self.database.session() as session:
            closed = futures_paper.check_stops(session, self.settings, self.futures_marks)
            if closed:
                add_event(
                    session,
                    component="futures_paper",
                    event_type="protective_exit",
                    message=f"{closed} paper futures position(s) closed by stop/TP/liquidation",
                )
        return closed

    def snapshot_futures_portfolio(self) -> dict[str, object]:
        with self.database.session() as session:
            state = futures_paper.record_portfolio_snapshot(
                session, self.settings, self.futures_marks
            )
        return state

    def refresh_futures_candles(self) -> dict[str, int]:
        symbols = set(self.futures_marks.quotes()) if self.futures_marks is not None else None
        stats = refresh_recent_candles(
            self.settings,
            self.database,
            timeframe=self.settings.futures.timeframe,
            limit=4,
            symbols=symbols,
        )
        logger.info("Futures candle refresh: %s", stats)
        return stats

    def run_bot_traders(self) -> dict[str, int]:
        stats = bot_engine.run_bots(
            self.settings,
            self.database,
            self.futures_marks,
            streaming=self.streaming,
            exclude_timeframe="1s",
        )
        if stats["opened"] or stats["closed"]:
            logger.info("Bot runner: %s", stats)
        return stats

    def run_tick_bot_traders(self) -> dict[str, int]:
        stats = bot_engine.run_bots(
            self.settings,
            self.database,
            self.futures_marks,
            streaming=self.streaming,
            only_timeframe="1s",
        )
        if stats["opened"] or stats["closed"]:
            logger.info("Tick bot runner: %s", stats)
        return stats

    def refresh_bot_timeframes(self) -> dict[str, dict[str, int]]:
        with self.database.session() as session:
            timeframes = set(
                session.scalars(
                    select(BotAccount.timeframe).where(BotAccount.enabled.is_(True))
                ).all()
            )
        wanted = sorted(
            timeframe for timeframe in timeframes if timeframe in {"5m", "15m", "30m", "1h"}
        )
        if not wanted:
            return {}
        symbols = set(self.futures_marks.quotes()) if self.futures_marks is not None else None
        stats: dict[str, dict[str, int]] = {}
        for timeframe in wanted:
            stats[timeframe] = refresh_recent_candles(
                self.settings,
                self.database,
                timeframe=timeframe,
                limit=3,
                symbols=symbols,
            )
        logger.info("Bot timeframe candle refresh: %s", stats)
        return stats

    def audit_brackets(self) -> dict[str, int]:
        with self.database.session() as session:
            counts = unprotected_counts(session)
            if counts["bots"] or counts["futures"]:
                add_event(
                    session,
                    component="paper_execution",
                    severity="warning",
                    event_type="unprotected_positions",
                    message=(
                        f"Unprotected positions detected: bots={counts['bots']} "
                        f"futures={counts['futures']}"
                    ),
                )
        if counts["bots"] or counts["futures"]:
            logger.warning("Unprotected positions: %s", counts)
        return counts
