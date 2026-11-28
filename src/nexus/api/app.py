"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from nexus.api.routes import router
from nexus.core.logging import configure_logging
from nexus.core.safety import assert_paper_mode
from nexus.core.scheduler import MarketScheduler
from nexus.core.settings import Settings, get_settings
from nexus.storage.db import Database

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)
    assert_paper_mode(settings)
    settings.ensure_directories()
    database = Database(settings.database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.create_all()
        scheduler: MarketScheduler | None = None
        if settings.analysis.scheduler_enabled:
            scheduler = MarketScheduler(settings, database)
            scheduler.start()
        app.state.scheduler = scheduler
        logger.info(
            "%s starting (paper mode, %s)",
            settings.app.name,
            settings.app.environment,
        )
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown()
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
