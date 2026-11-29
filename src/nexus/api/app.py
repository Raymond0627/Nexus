"""FastAPI application factory."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.api import queries
from nexus.api.routes import router
from nexus.core.logging import configure_logging
from nexus.core.safety import assert_paper_mode
from nexus.core.scheduler import MarketScheduler
from nexus.core.settings import Settings, get_settings
from nexus.storage.db import Database
from nexus.streaming.service import StreamingService

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    assert_paper_mode(settings)
    settings.ensure_directories()
    database = Database(settings.database_url)
    futures_marks = (
        FuturesMarkFeed(
            base_url=settings.futures.mark_base_url,
            symbols=settings.futures.symbols,
            refresh_seconds=settings.futures.mark_refresh_seconds,
        )
        if settings.futures.enabled
        else None
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.create_all()
        cache_stop: threading.Event | None = None
        cache_thread: threading.Thread | None = None
        if settings.app.environment != "test":
            cache_stop = threading.Event()

            def warm_market_cache() -> None:
                while not cache_stop.is_set():
                    try:
                        with database.session() as session:
                            queries.market_rows(session, settings)
                            if settings.futures.enabled:
                                queries.futures_market_rows(session, settings)
                    except Exception:  # pragma: no cover - startup resilience
                        logger.exception("Market cache warmup failed")
                    if cache_stop.wait(60):
                        return

            cache_thread = threading.Thread(
                target=warm_market_cache,
                name="nexus-cache-warmup",
                daemon=True,
            )
            cache_thread.start()
        scheduler: MarketScheduler | None = None
        streaming: StreamingService | None = None
        if futures_marks is not None and settings.app.environment != "test":
            futures_marks.start()
        if settings.streaming.enabled and settings.app.environment != "test":
            streaming = StreamingService(settings, feed=futures_marks)
            streaming.start()
        if settings.analysis.scheduler_enabled:
            scheduler = MarketScheduler(
                settings,
                database,
                futures_marks=futures_marks,
                streaming=streaming,
            )
            scheduler.start()
        app.state.scheduler = scheduler
        app.state.streaming = streaming
        app.state.futures_marks = futures_marks
        logger.info(
            "%s starting (paper mode, %s)",
            settings.app.name,
            settings.app.environment,
        )
        try:
            yield
        finally:
            if cache_stop is not None:
                cache_stop.set()
            if cache_thread is not None:
                cache_thread.join(timeout=2)
            if scheduler is not None:
                scheduler.shutdown()
            if streaming is not None:
                streaming.stop()
            if futures_marks is not None:
                futures_marks.stop()
                futures_marks.close()
            database.dispose()
            logger.info("NEXUS API stopped")

    app = FastAPI(
        title=settings.app.name,
        version="0.1.0",
        description="Local-first crypto intelligence and paper-trading research platform.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.scheduler = None
    app.state.streaming = None
    app.state.futures_marks = futures_marks

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            settings.app.dashboard_origin,
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.include_router(router, prefix="/api")

    @app.get("/", include_in_schema=False)
    def root() -> dict:
        return {
            "app": settings.app.name,
            "phase": "Phase 9–14",
            "paper_mode": True,
            "docs": "/docs",
            "dashboard": settings.app.dashboard_origin,
        }

    return app
