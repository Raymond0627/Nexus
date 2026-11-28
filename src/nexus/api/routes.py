"""FastAPI routes for the NEXUS dashboard."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from nexus.api import queries
from nexus.api.schemas import (
    AssetDetailResponse,
    CandlesResponse,
    DerivativesResponse,
    EventRow,
    MacroResponse,
    MarketsResponse,
    MetaResponse,
    NewsDetailResponse,
    NewsIntelligenceResponse,
    NewsListResponse,
    OnchainResponse,
    OverviewResponse,
    SystemHealth,
    TechnicalIntelligenceResponse,
)
from nexus.core.settings import Settings, get_secrets
from nexus.storage.repositories import get_asset

router = APIRouter()


def get_session(request: Request) -> Iterator[Session]:
    database = request.app.state.database
    with database.session() as session:
        yield session


def get_settings_from_app(request: Request) -> Settings:
    return request.app.state.settings


@router.get("/meta", response_model=MetaResponse)
def get_meta(request: Request) -> dict:
    return queries.meta(get_settings_from_app(request))


@router.get("/health", response_model=SystemHealth)
def get_health(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    scheduler = getattr(request.app.state, "scheduler", None)
    return queries.health(
        session,
        settings,
        scheduler_running=bool(scheduler and scheduler.running),
    )


@router.get("/markets", response_model=MarketsResponse)
def get_markets(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    rows = queries.market_rows(session, settings)
    return {"as_of": queries.as_of(), "count": len(rows), "rows": rows}


@router.get("/overview", response_model=OverviewResponse)
def get_overview(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    rows = queries.market_rows(session, settings)
    scheduler = getattr(request.app.state, "scheduler", None)
    health = queries.health(
        session,
        settings,
        scheduler_running=bool(scheduler and scheduler.running),
    )
    secrets = get_secrets()
    opportunities = sorted(
        [row for row in rows if row["technical_score"] is not None],
        key=lambda row: row["technical_score"],
        reverse=True,
    )[:5]
    account = {
        "paper_mode": settings.trading.mode == "paper",
        "starting_balance": settings.trading.starting_balance,
        "equity": settings.trading.starting_balance,
        "today_pnl_pct": 0.0,
        "open_positions": 0,
        "max_open_positions": settings.trading.max_open_positions,
        "max_drawdown_pct": 0.0,
        "manual_approval_required": settings.trading.manual_approval_required,
    }
    return {
        "as_of": queries.as_of(),
        "account": account,
        "regime": queries.market_regime(rows),
        "opportunities": opportunities,
        "engines": health["engines"],
        "health": health,
        "recent_events": queries.event_rows(session, 8),
        "latest_news": queries.news_rows(session, limit=5),
        "news_count": queries.news_count(session),
        "integrations": {
            "deepseek_configured": secrets.has_ai,
            "obsidian_configured": secrets.has_obsidian,
            "ai_enabled": settings.ai.enabled,
            "obsidian_enabled": settings.obsidian.enabled,
        },
    }


@router.get("/assets/detail", response_model=AssetDetailResponse)
def get_asset_detail(
    request: Request,
    symbol: str = Query(..., min_length=3, max_length=32),
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    detail = queries.asset_detail(session, settings, symbol.upper().strip())
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown asset: {symbol}")
    asset, summary, snapshot = detail
    return {
        "symbol": asset.symbol,
        "base": asset.base,
        "quote": asset.quote,
        "rank": asset.rank,
        "exchange": asset.exchange,
        "liquidity_status": asset.liquidity_status,
        "summary": summary,
        "snapshot": snapshot,
        "timeframes": settings.analysis.timeframes,
    }


@router.get("/assets/candles", response_model=CandlesResponse)
def get_asset_candles(
    request: Request,
    symbol: str = Query(..., min_length=3, max_length=32),
    timeframe: str = Query(default="1h"),
    limit: int = Query(default=300, ge=50, le=1000),
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    normalized = symbol.upper().strip()
    timeframe = timeframe.lower()
    if timeframe not in settings.analysis.timeframes:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported timeframe {timeframe!r}; choose {settings.analysis.timeframes}",
        )
    asset = get_asset(session, normalized)
    if asset is None:
        raise HTTPException(status_code=404, detail=f"Unknown asset: {symbol}")
    points = queries.candle_points(session, settings, normalized, timeframe, limit=limit)
    return {
        "symbol": normalized,
        "timeframe": timeframe,
        "count": len(points),
        "points": points,
    }


@router.get("/intelligence/technical", response_model=TechnicalIntelligenceResponse)
def get_technical_intelligence(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    rows = queries.market_rows(session, settings)
    scored = [row for row in rows if row["technical_score"] is not None]
    top = sorted(scored, key=lambda row: row["technical_score"], reverse=True)[:8]
    weak = sorted(scored, key=lambda row: row["technical_score"])[:8]
    trend_counts: dict[str, int] = {}
    volatility_counts: dict[str, int] = {}
    for row in rows:
        trend_counts[row["trend_regime"]] = trend_counts.get(row["trend_regime"], 0) + 1
        volatility_counts[row["volatility_regime"]] = (
            volatility_counts.get(row["volatility_regime"], 0) + 1
        )
    engine = queries.engine_statuses()[0]
    return {
        "as_of": queries.as_of(),
        "engine": engine,
        "trend_counts": trend_counts,
        "volatility_counts": volatility_counts,
        "top_opportunities": top,
        "weak_assets": weak,
    }


@router.get("/system/events", response_model=list[EventRow])
def get_events(
    session: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict]:
    return queries.event_rows(session, limit)


@router.get("/news", response_model=NewsListResponse)
def get_news(
    session: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=200),
    asset: str | None = Query(default=None, max_length=16),
    category: str | None = Query(default=None, max_length=32),
    direction: str | None = Query(default=None, max_length=16),
    high_impact: bool | None = Query(default=None),
) -> dict:
    rows = queries.news_rows(
        session,
        limit=limit,
        asset=asset,
        category=category,
        direction=direction,
        high_impact=high_impact,
    )
    return {"as_of": queries.as_of(), "count": len(rows), "rows": rows}


@router.get("/news/{event_id}", response_model=NewsDetailResponse)
def get_news_detail(
    event_id: str,
    session: Session = Depends(get_session),
) -> dict:
    detail = queries.news_detail(session, event_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown news event: {event_id}")
    return detail


@router.get("/intelligence/news", response_model=NewsIntelligenceResponse)
def get_news_intelligence(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    return queries.news_intelligence(session, settings)


@router.get("/intelligence/derivatives", response_model=DerivativesResponse)
def get_derivatives_intelligence(
    session: Session = Depends(get_session),
) -> dict:
    return queries.derivatives_summary(session)


@router.get("/intelligence/onchain", response_model=OnchainResponse)
def get_onchain_intelligence(
    session: Session = Depends(get_session),
) -> dict:
    return queries.onchain_summary(session)


@router.get("/intelligence/macro", response_model=MacroResponse)
def get_macro_intelligence(
    session: Session = Depends(get_session),
) -> dict:
    return queries.macro_summary(session)
