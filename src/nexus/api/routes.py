"""FastAPI routes for the NEXUS dashboard."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from nexus.adapters.derivatives.marks import FuturesMarkFeed
from nexus.ai.news_actions import NewsAIError, analyze_event, translate_event
from nexus.api import queries
from nexus.api.schemas import (
    AssetDetailResponse,
    BotConfigRequest,
    BotConfigResponse,
    BotsResponse,
    BotSummary,
    BotToggleResponse,
    CandlesResponse,
    DerivativesResponse,
    DirectionalResponse,
    EventRow,
    FuturesAccountResponse,
    FuturesActionResponse,
    FuturesMarketResponse,
    FuturesOrderBookResponse,
    FuturesOrderRequest,
    FuturesRiskResponse,
    FuturesSignalsResponse,
    FuturesTicksResponse,
    KillSwitchRequest,
    KillSwitchResponse,
    MacroResponse,
    MarketsResponse,
    MetaResponse,
    NewsDetailResponse,
    NewsIntelligenceResponse,
    NewsListResponse,
    ObservationResponse,
    OnchainResponse,
    OverviewResponse,
    PaperAccountResponse,
    PaperActionResponse,
    PaperOrderRequest,
    PredictionsResponse,
    ResearchPreviewResponse,
    RiskStatusResponse,
    SignalOrderRequest,
    SignalsResponse,
    SystemHealth,
    TechnicalIntelligenceResponse,
)
from nexus.core.observation import observation_status
from nexus.core.settings import Settings, get_secrets
from nexus.execution import bots as bot_engine
from nexus.execution import futures_paper
from nexus.execution import paper as paper_engine
from nexus.execution.bot_backtest import latest_bot_backtest
from nexus.execution.futures_paper import FuturesPaperError
from nexus.execution.paper import PaperError
from nexus.execution.strategies import STRATEGIES, normalize_strategy_key
from nexus.intelligence import futures_signals as futures_signal_engine
from nexus.intelligence import signals as signal_engine
from nexus.quant.model import latest_directional_predictions, latest_predictions
from nexus.reporting.daily import render_daily_report
from nexus.storage.models import NewsEvent, NewsEventAsset
from nexus.storage.repositories import (
    add_event,
    get_asset,
    get_assets,
    latest_derivatives,
    latest_snapshots,
)

router = APIRouter()

CHART_TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h", "1d")
_TICKS_SEED_CACHE: dict[str, tuple[float, list[tuple[datetime, float]]]] = {}
_TICKS_SEED_LOCK = threading.Lock()
_TICKS_SEED_TTL = 30.0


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


@router.get("/streaming/status")
def get_streaming_status(request: Request) -> dict:
    streaming = getattr(request.app.state, "streaming", None)
    if streaming is None:
        return {
            "enabled": False,
            "running": False,
            "connected": False,
            "message": "Streaming ingest is disabled or not configured.",
        }
    return streaming.status()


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
    account_state = paper_engine.account_state(session, settings)
    account = {
        "paper_mode": settings.trading.mode == "paper",
        "starting_balance": settings.trading.starting_balance,
        "equity": account_state["equity"],
        "today_pnl_pct": account_state["today_pnl_pct"],
        "open_positions": account_state["open_positions"],
        "max_open_positions": settings.trading.max_open_positions,
        "max_drawdown_pct": account_state["max_drawdown_pct"],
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
        "timeframes": list(
            dict.fromkeys(
                [
                    *CHART_TIMEFRAMES,
                    *settings.analysis.timeframes,
                    *([settings.futures.timeframe] if settings.futures.enabled else []),
                ]
            )
        ),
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
    supported = set(CHART_TIMEFRAMES) | set(settings.analysis.timeframes)
    if settings.futures.enabled:
        supported.add(settings.futures.timeframe)
    if timeframe not in supported:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported timeframe {timeframe!r}; choose {sorted(supported)}",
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


@router.post("/news/{event_id}/translate", response_model=NewsDetailResponse)
def translate_news_event(
    event_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    event = session.get(NewsEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Unknown news event: {event_id}")
    session.commit()
    try:
        translate_event(
            get_settings_from_app(request),
            request.app.state.database,
            event_id,
        )
    except NewsAIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.expire_all()
    detail = queries.news_detail(session, event_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown news event: {event_id}")
    return detail


@router.post("/news/{event_id}/analyze", response_model=NewsDetailResponse)
def analyze_news_event(
    event_id: str,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    event = session.get(NewsEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail=f"Unknown news event: {event_id}")
    assets = [
        row.asset
        for row in session.query(NewsEventAsset).filter(NewsEventAsset.event_id == event_id).all()
    ]
    session.commit()
    try:
        analyze_event(
            get_settings_from_app(request),
            request.app.state.database,
            event_id,
            assets,
        )
    except NewsAIError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    session.expire_all()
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


@router.get("/intelligence/predictions", response_model=PredictionsResponse)
def get_predictions(request: Request) -> dict:
    result = latest_predictions(request.app.state.database)
    return {
        "as_of": queries.as_of(),
        "model": result["model"],
        "count": len(result["rows"]),
        "rows": result["rows"],
    }


def _paper_state(request: Request, session: Session) -> dict:
    return paper_engine.account_state(session, get_settings_from_app(request))


@router.get("/intelligence/signals", response_model=SignalsResponse)
def get_signals(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return signal_engine.aggregate_signals(session, get_settings_from_app(request))


@router.get("/risk/status", response_model=RiskStatusResponse)
def get_risk_status(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    checks, account, positions = signal_engine.risk_checks(session, settings)
    path = settings.resolve_path(settings.trading.kill_switch_file)
    return {
        "as_of": queries.as_of(),
        "kill_switch_active": path.exists(),
        "kill_switch_path": str(path),
        "checks": checks,
        "account": account,
        "limits": {
            "risk_per_trade_pct": settings.trading.risk_per_trade_pct,
            "max_stake_pct": settings.trading.max_stake_pct,
            "daily_loss_limit_pct": settings.trading.daily_loss_limit_pct,
            "max_open_positions": settings.trading.max_open_positions,
            "max_total_exposure_pct": settings.trading.max_total_exposure_pct,
            "max_correlation": settings.trading.max_correlation,
            "fee_pct": settings.trading.fee_pct,
            "slippage_bps": settings.trading.slippage_bps,
        },
        "open_symbols": [position.symbol for position in positions],
    }


@router.get("/risk/kill-switch", response_model=KillSwitchResponse)
def get_kill_switch(request: Request) -> dict:
    settings = get_settings_from_app(request)
    path = settings.resolve_path(settings.trading.kill_switch_file)
    active = path.exists()
    return {
        "as_of": queries.as_of(),
        "active": active,
        "path": str(path),
        "message": "Kill switch active" if active else "Kill switch inactive",
    }


@router.post("/risk/kill-switch", response_model=KillSwitchResponse)
def set_kill_switch(
    payload: KillSwitchRequest,
    request: Request,
) -> dict:
    settings = get_settings_from_app(request)
    result = signal_engine.set_kill_switch(settings, active=payload.active)
    with request.app.state.database.session() as session:
        add_event(
            session,
            component="risk",
            severity="warning" if payload.active else "info",
            event_type="kill_switch",
            message=(
                "Paper trading halted by the manual kill switch"
                if payload.active
                else "Paper trading kill switch cleared"
            ),
        )
    return {
        "as_of": queries.as_of(),
        "active": result["active"],
        "path": result["path"],
        "message": "Kill switch active" if result["active"] else "Kill switch inactive",
    }


@router.post("/paper/orders/from-signal", response_model=PaperActionResponse)
def create_order_from_signal(
    payload: SignalOrderRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    signal = signal_engine.signal_for_symbol(session, settings, payload.symbol)
    if signal is None:
        raise HTTPException(status_code=404, detail=f"No signal for {payload.symbol}")
    if not signal["tradeable"]:
        reason = signal["blockers"][0] if signal["blockers"] else f"Signal is {signal['side']}"
        raise HTTPException(status_code=400, detail=f"Signal is not tradeable: {reason}")
    try:
        order = paper_engine.create_order(
            session,
            settings,
            symbol=signal["symbol"],
            stake=signal["stake"],
            stop_price=signal["stop_price"],
            origin="signal",
        )
    except PaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": (f"Signal order {order.id} for {order.symbol} is pending manual approval"),
        "account": _paper_state(request, session),
    }


@router.get("/research/preview", response_model=ResearchPreviewResponse)
def get_research_preview(request: Request) -> dict:
    settings = get_settings_from_app(request)
    path, markdown = render_daily_report(settings, request.app.state.database)
    secrets = get_secrets()
    return {
        "as_of": queries.as_of(),
        "obsidian_configured": secrets.has_obsidian,
        "vault": settings.obsidian.vault,
        "base_url": secrets.obsidian_base_url or settings.obsidian.base_url,
        "note_path": str(path),
        "markdown": markdown,
    }


@router.get("/observation/status", response_model=ObservationResponse)
def get_observation_status(request: Request) -> dict:
    return observation_status(get_settings_from_app(request), request.app.state.database)


@router.get("/paper/account", response_model=PaperAccountResponse)
def get_paper_account(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return _paper_state(request, session)


@router.post("/paper/orders", response_model=PaperActionResponse)
def create_paper_order(
    payload: PaperOrderRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        order = paper_engine.create_order(
            session,
            get_settings_from_app(request),
            symbol=payload.symbol,
            stake=payload.stake,
            stop_price=payload.stop_price,
        )
    except PaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Order {order.id} is pending manual approval",
        "account": _paper_state(request, session),
    }


@router.post("/paper/orders/{order_id}/approve", response_model=PaperActionResponse)
def approve_paper_order(
    order_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        position = paper_engine.approve_order(session, get_settings_from_app(request), order_id)
    except PaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Order {order_id} filled as position {position.id}",
        "account": _paper_state(request, session),
    }


@router.post("/paper/orders/{order_id}/reject", response_model=PaperActionResponse)
def reject_paper_order(
    order_id: int,
    request: Request,
    reason: str = Query(default="Rejected by user", max_length=200),
    session: Session = Depends(get_session),
) -> dict:
    try:
        paper_engine.reject_order(session, order_id, reason)
    except PaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Order {order_id} rejected",
        "account": _paper_state(request, session),
    }


@router.post("/paper/positions/{position_id}/close", response_model=PaperActionResponse)
def close_paper_position(
    position_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    try:
        position = paper_engine.close_position(session, get_settings_from_app(request), position_id)
    except PaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Position {position_id} closed at {position.exit_price:.6f}",
        "account": _paper_state(request, session),
    }


@router.post("/paper/check-stops", response_model=PaperActionResponse)
def check_paper_stops(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    stopped = paper_engine.check_stops(session, get_settings_from_app(request))
    return {
        "ok": True,
        "message": f"{stopped} position(s) closed by stop",
        "account": _paper_state(request, session),
    }


def _futures_feed(request: Request) -> FuturesMarkFeed | None:
    return getattr(request.app.state, "futures_marks", None)


def _futures_account(request: Request, session: Session) -> dict:
    return futures_paper.account_state(
        session,
        get_settings_from_app(request),
        _futures_feed(request),
    )


def _futures_market(session: Session, request: Request) -> dict:
    settings = get_settings_from_app(request)
    feed = _futures_feed(request)
    live = feed.quotes() if feed is not None else {}
    snapshots = latest_snapshots(session)
    derivatives = latest_derivatives(session)
    now = datetime.now(UTC)
    symbols = settings.futures.symbols or [asset.symbol for asset in get_assets(session)]
    rows = []
    for symbol in symbols:
        quote = live.get(symbol)
        snapshot = snapshots.get(symbol)
        if quote is not None:
            rows.append(
                {
                    "symbol": quote.symbol,
                    "mark_price": quote.mark_price,
                    "index_price": quote.index_price,
                    "funding_rate": quote.funding_rate,
                    "next_funding_time": quote.next_funding_time.isoformat()
                    if quote.next_funding_time
                    else None,
                    "updated_at": quote.updated_at.isoformat(),
                    "age_seconds": max(0.0, (now - quote.updated_at).total_seconds()),
                    "change_24h_pct": (float(snapshot.change_24h_pct) if snapshot else 0.0),
                    "quote_volume": (float(snapshot.quote_volume) if snapshot else 0.0),
                }
            )
            continue
        if snapshot is None or snapshot.last_price <= 0:
            continue
        observed = snapshot.observed_at
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        metric = derivatives.get(symbol)
        rows.append(
            {
                "symbol": symbol,
                "mark_price": float(snapshot.last_price),
                "index_price": float(snapshot.last_price),
                "funding_rate": float(metric.funding_rate) if metric else 0.0,
                "next_funding_time": None,
                "updated_at": observed.isoformat(),
                "age_seconds": max(0.0, (now - observed).total_seconds()),
                "change_24h_pct": float(snapshot.change_24h_pct),
                "quote_volume": float(snapshot.quote_volume),
            }
        )
    return {"as_of": queries.as_of(), "count": len(rows), "quotes": rows}


@router.get("/futures/orderbook", response_model=FuturesOrderBookResponse)
def get_futures_orderbook(
    request: Request,
    symbol: str = Query(..., min_length=3, max_length=32),
    limit: int = Query(default=10, ge=5, le=20),
) -> dict:
    settings = get_settings_from_app(request)
    normalized = symbol.upper().strip()
    exchange_symbol = normalized.replace("/", "")
    now = queries.as_of()
    try:
        response = httpx.get(
            f"{settings.futures.mark_base_url.rstrip('/')}/fapi/v1/depth",
            params={"symbol": exchange_symbol, "limit": limit},
            timeout=5.0,
            headers={"User-Agent": "nexus-crypto-ai/0.1.0 (paper futures depth)"},
        )
        response.raise_for_status()
        payload = response.json()
        bids = [[float(price), float(qty)] for price, qty in payload.get("bids", [])]
        asks = [[float(price), float(qty)] for price, qty in payload.get("asks", [])]
        spread = asks[0][0] - bids[0][0] if asks and bids else 0.0
        return {
            "as_of": now,
            "symbol": normalized,
            "bids": bids,
            "asks": asks,
            "spread": spread,
            "updated_at": datetime.now(UTC).isoformat(),
            "error": None,
        }
    except (httpx.HTTPError, TypeError, ValueError) as exc:
        return {
            "as_of": now,
            "symbol": normalized,
            "bids": [],
            "asks": [],
            "spread": 0.0,
            "updated_at": datetime.now(UTC).isoformat(),
            "error": str(exc)[:200],
        }


@router.get("/futures/ticks", response_model=FuturesTicksResponse)
def get_futures_ticks(
    request: Request,
    symbol: str = Query(..., min_length=3, max_length=32),
    limit: int = Query(default=300, ge=10, le=300),
) -> dict:
    settings = get_settings_from_app(request)
    normalized = symbol.upper().strip()
    feed = _futures_feed(request)
    points = feed.history(normalized, limit) if feed is not None else []
    if len(points) < limit:
        key = f"{normalized}:{limit}"
        now = time.monotonic()
        with _TICKS_SEED_LOCK:
            cached = _TICKS_SEED_CACHE.get(key)
            seeded = cached[1] if cached is not None and cached[0] > now else None
        if seeded is None:
            try:
                response = httpx.get(
                    f"{settings.providers.binance_base_url.rstrip('/')}/api/v3/klines",
                    params={
                        "symbol": normalized.replace("/", ""),
                        "interval": "1s",
                        "limit": limit,
                    },
                    timeout=5.0,
                    headers={"User-Agent": "nexus-crypto-ai/0.1.0 (1s chart seed)"},
                )
                response.raise_for_status()
                payload = response.json()
                seeded = [
                    (
                        datetime.fromtimestamp(int(row[0]) / 1000.0, tz=UTC),
                        float(row[4]),
                    )
                    for row in payload
                    if isinstance(row, list) and len(row) > 4
                ]
                with _TICKS_SEED_LOCK:
                    _TICKS_SEED_CACHE[key] = (
                        now + _TICKS_SEED_TTL,
                        seeded,
                    )
            except (httpx.HTTPError, TypeError, ValueError, IndexError):
                seeded = []
        if seeded:
            merged = {timestamp: price for timestamp, price in seeded}
            merged.update({timestamp: price for timestamp, price in points})
            points = sorted(merged.items())[-limit:]
    return {
        "as_of": queries.as_of(),
        "symbol": normalized,
        "count": len(points),
        "ticks": [
            {"time": timestamp.isoformat(), "price": price} for timestamp, price in points[-limit:]
        ],
    }


@router.get("/futures/market", response_model=FuturesMarketResponse)
def get_futures_market(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return _futures_market(session, request)


@router.get("/futures/account", response_model=FuturesAccountResponse)
def get_futures_account(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return _futures_account(request, session)


@router.get("/futures/risk", response_model=FuturesRiskResponse)
def get_futures_risk(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    checks, account, positions = futures_paper.risk_checks(
        session, settings, _futures_feed(request)
    )
    path = settings.resolve_path(settings.futures.kill_switch_file)
    return {
        "as_of": queries.as_of(),
        "kill_switch_active": path.exists(),
        "checks": checks,
        "account": account,
        "open_symbols": [position.symbol for position in positions],
        "limits": {
            "max_leverage": settings.futures.max_leverage,
            "default_leverage": settings.futures.default_leverage,
            "max_positions": settings.futures.max_positions,
            "risk_per_trade_pct": settings.futures.risk_per_trade_pct,
            "max_margin_pct": settings.futures.max_margin_pct,
            "max_total_margin_pct": settings.futures.max_total_margin_pct,
            "max_notional_pct": settings.futures.max_notional_pct,
            "daily_loss_limit_pct": settings.futures.daily_loss_limit_pct,
            "taker_fee_pct": settings.futures.taker_fee_pct,
            "slippage_bps": settings.futures.slippage_bps,
            "maintenance_margin_pct": settings.futures.maintenance_margin_pct,
        },
    }


@router.get("/futures/signals", response_model=FuturesSignalsResponse)
def get_futures_signals(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    return futures_signal_engine.futures_signals(
        session,
        get_settings_from_app(request),
        _futures_feed(request),
    )


@router.post("/futures/orders", response_model=FuturesActionResponse)
def create_futures_order(
    payload: FuturesOrderRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    try:
        order = futures_paper.create_order(
            session,
            settings,
            _futures_feed(request),
            symbol=payload.symbol,
            side=payload.side,
            margin=payload.margin,
            leverage=payload.leverage,
            stop_price=payload.stop_price,
            take_profit_price=payload.take_profit_price,
        )
    except FuturesPaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": (f"Futures order {order.id} for {order.symbol} is pending approval"),
        "account": _futures_account(request, session),
    }


@router.post("/futures/orders/quick", response_model=FuturesActionResponse)
def create_quick_futures_order(
    payload: FuturesOrderRequest,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    feed = _futures_feed(request)
    try:
        order = futures_paper.create_order(
            session,
            settings,
            feed,
            symbol=payload.symbol,
            side=payload.side,
            margin=payload.margin,
            leverage=payload.leverage,
            stop_price=payload.stop_price,
            take_profit_price=payload.take_profit_price,
            origin="quick",
        )
        position = futures_paper.approve_order(session, settings, feed, order.id)
    except FuturesPaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": (
            f"Quick paper fill: {position.side} {position.symbol} at {position.entry_price:.6f}"
        ),
        "account": _futures_account(request, session),
    }


@router.post("/futures/orders/{order_id}/approve", response_model=FuturesActionResponse)
def approve_futures_order(
    order_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    try:
        position = futures_paper.approve_order(session, settings, _futures_feed(request), order_id)
    except FuturesPaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Futures order {order_id} filled as position {position.id}",
        "account": _futures_account(request, session),
    }


@router.post("/futures/orders/{order_id}/reject", response_model=FuturesActionResponse)
def reject_futures_order(
    order_id: int,
    request: Request,
    reason: str = Query(default="Rejected by user", max_length=200),
    session: Session = Depends(get_session),
) -> dict:
    try:
        futures_paper.reject_order(session, order_id, reason)
    except FuturesPaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"Futures order {order_id} rejected",
        "account": _futures_account(request, session),
    }


@router.post("/futures/positions/{position_id}/close", response_model=FuturesActionResponse)
def close_futures_position(
    position_id: int,
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    settings = get_settings_from_app(request)
    try:
        position = futures_paper.close_position(
            session, settings, _futures_feed(request), position_id
        )
    except FuturesPaperError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": (
            f"Futures position {position_id} closed at {position.exit_price:.6f}; "
            f"net P&L {position.realized_pnl:+.2f}"
        ),
        "account": _futures_account(request, session),
    }


@router.post("/futures/check-stops", response_model=FuturesActionResponse)
def check_futures_stops(
    request: Request,
    session: Session = Depends(get_session),
) -> dict:
    closed = futures_paper.check_stops(
        session, get_settings_from_app(request), _futures_feed(request)
    )
    return {
        "ok": True,
        "message": f"{closed} futures position(s) closed by stop/TP/liquidation",
        "account": _futures_account(request, session),
    }


@router.get("/intelligence/directional", response_model=DirectionalResponse)
def get_directional_predictions(request: Request) -> dict:
    result = latest_directional_predictions(request.app.state.database)
    return {
        "as_of": queries.as_of(),
        "model": result["model"],
        "count": len(result["rows"]),
        "rows": result["rows"],
    }


@router.get("/bots", response_model=BotsResponse)
def get_bots(
    request: Request,
) -> dict:
    bots = bot_engine.bot_summaries(
        get_settings_from_app(request),
        request.app.state.database,
        _futures_feed(request),
    )
    return {"as_of": queries.as_of(), "count": len(bots), "bots": bots}


@router.get("/bots/backtest")
def get_bot_backtest(request: Request) -> dict:
    result = latest_bot_backtest(get_settings_from_app(request))
    if result is None:
        return {"available": False}
    return {"available": True, **result}


@router.get("/bots/trades")
def get_bot_trades(
    request: Request,
    key: str | None = None,
    symbol: str | None = None,
    limit: int = 500,
) -> dict:
    return bot_engine.bot_trades(
        get_settings_from_app(request),
        request.app.state.database,
        key=key,
        symbol=symbol,
        limit=limit,
    )


@router.get("/bots/{key}", response_model=BotSummary)
def get_bot_detail(
    key: str,
    request: Request,
) -> dict:
    bot = bot_engine.bot_detail(
        get_settings_from_app(request),
        request.app.state.database,
        _futures_feed(request),
        key,
    )
    if bot is None:
        raise HTTPException(status_code=404, detail=f"Unknown bot: {key}")
    return bot


@router.get("/bots/{key}/signals")
def get_bot_signals(
    key: str,
    request: Request,
    limit: int = 3,
) -> dict:
    settings = get_settings_from_app(request)
    database = request.app.state.database
    detail = bot_engine.bot_detail(settings, database, _futures_feed(request), key)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"Unknown bot: {key}")
    timeframe = str(detail.get("timeframe", "1m"))
    feed = _futures_feed(request)
    streaming = getattr(request.app.state, "streaming", None)
    microstructure = {}
    if streaming is not None and hasattr(streaming, "microstructure"):
        microstructure = {
            symbol: streaming.microstructure(symbol) for symbol in settings.streaming.symbols
        }
    if timeframe == "1s":
        candidates = bot_engine.tick_scalper_signals(feed, settings, microstructure=microstructure)
    else:
        with database.session() as session:
            snapshot = bot_engine.intelligence_snapshot(
                session,
                settings,
                database,
                timeframe=timeframe,
                microstructure=microstructure,
            )
            candidates = bot_engine.strategy_signals(key, snapshot, settings)
    equity = float(detail["equity"])
    leverage = min(settings.bots.default_leverage, settings.bots.max_leverage)
    is_tick = timeframe == "1s"
    risk_pct = 0.05 if is_tick else settings.bots.risk_per_trade_pct
    risk_budget = equity * risk_pct / 100.0
    margin_cap_pct = 0.05 if is_tick else 0.2
    notional_cap = 0.5 if is_tick else 1.5
    strategy = STRATEGIES[normalize_strategy_key(key)]
    tp_multiple = 1.0 if is_tick else strategy.tp_multiple
    rows: list[dict] = []
    for candidate in candidates:
        price = candidate.get("price")
        if price is None or float(price) <= 0:
            continue
        price = float(price)
        stop_distance = float(candidate["stop_distance"])
        if is_tick:
            stop_distance = 0.003
            tp_distance = 0.005
        else:
            tp_distance = stop_distance * tp_multiple
        notional = min(risk_budget / stop_distance, equity * notional_cap)
        margin = min(notional / leverage, equity * margin_cap_pct)
        if margin < 10:
            continue
        side = str(candidate["side"])
        if side == "long":
            stop_price = price * (1.0 - stop_distance)
            take_profit_price = price * (1.0 + tp_distance)
        else:
            stop_price = price * (1.0 + stop_distance)
            take_profit_price = price * (1.0 - tp_distance)
        rows.append(
            {
                "symbol": candidate["symbol"],
                "base": candidate["asset"],
                "side": side,
                "score": round(float(candidate["score"]), 4),
                "confidence": round(float(candidate["confidence"]), 4),
                "price": round(price, 8),
                "margin": round(margin, 2),
                "leverage": leverage,
                "notional": round(margin * leverage, 2),
                "stop_price": round(stop_price, 8),
                "take_profit_price": round(take_profit_price, 8),
                "stop_distance_pct": round(stop_distance * 100.0, 2),
                "technical_score": round(float(candidate["technical"]), 4),
                "news_score": round(float(candidate["news"]), 4),
                "ai_news_score": round(float(candidate["ai_news"]), 4),
                "onchain_score": round(float(candidate["onchain"]), 4),
                "derivatives_score": round(float(candidate["derivative"]), 4),
                "macro_score": round(float(candidate["macro"]), 4),
                "breadth_score": round(float(candidate["breadth"]), 4),
                "reasons": candidate["reasons"],
            }
        )
        if len(rows) >= max(1, min(limit, 10)):
            break
    return {
        "bot": key,
        "name": detail["name"],
        "count": len(rows),
        "signals": rows,
    }


@router.patch("/bots/{key}/config", response_model=BotConfigResponse)
def configure_bot(
    key: str,
    payload: BotConfigRequest,
    request: Request,
) -> dict:
    try:
        bot = bot_engine.set_bot_timeframe(
            get_settings_from_app(request),
            request.app.state.database,
            key,
            payload.timeframe,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if bot is None:
        raise HTTPException(status_code=404, detail=f"Unknown bot: {key}")
    return {
        "ok": True,
        "message": f"{bot['name']} timeframe set to {bot['timeframe']}",
        "bot": bot,
    }


@router.post("/bots/{key}/start", response_model=BotToggleResponse)
def start_bot(
    key: str,
    request: Request,
) -> dict:
    bot = bot_engine.set_bot_enabled(
        get_settings_from_app(request),
        request.app.state.database,
        key,
        True,
    )
    if bot is None:
        raise HTTPException(status_code=404, detail=f"Unknown bot: {key}")
    return {
        "ok": True,
        "message": f"{bot['name']} started in paper mode",
        "bot": bot,
    }


@router.post("/bots/{key}/stop", response_model=BotToggleResponse)
def stop_bot(
    key: str,
    request: Request,
) -> dict:
    bot = bot_engine.set_bot_enabled(
        get_settings_from_app(request),
        request.app.state.database,
        key,
        False,
    )
    if bot is None:
        raise HTTPException(status_code=404, detail=f"Unknown bot: {key}")
    return {
        "ok": True,
        "message": f"{bot['name']} stopped; existing positions remain protected",
        "bot": bot,
    }
