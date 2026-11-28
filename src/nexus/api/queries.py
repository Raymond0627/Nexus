"""Read-only query services used by the API routes."""

from __future__ import annotations

import copy
import json
import math
import threading
import time
from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from nexus import __version__
from nexus.ai.news_actions import detect_language
from nexus.core.settings import Settings, get_secrets
from nexus.intelligence.technical.features import compute_features, summarize
from nexus.storage.models import (
    Asset,
    MarketSnapshot,
    ModelRun,
    NewsCluster,
    NewsEvent,
    NewsEventAsset,
    PortfolioSnapshot,
)
from nexus.storage.repositories import (
    derivatives_count,
    get_assets,
    health_summary,
    latest_derivatives,
    latest_macro,
    latest_onchain,
    latest_snapshots,
    load_candles,
    macro_count,
    onchain_count,
    recent_events,
)

PHASE = "Phase 9–14"
MARKET_ROWS_TTL_SECONDS = 120.0
MARKET_ROWS_CANDLE_WINDOW = 320
_MARKET_ROWS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_MARKET_ROWS_LOCK = threading.Lock()
_HEALTH_SUMMARY_TTL_SECONDS = 30.0
_HEALTH_SUMMARY_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_HEALTH_SUMMARY_LOCK = threading.Lock()
ENGINE_DEFINITIONS = [
    ("technical", "Technical", "active", "Phase 3", "Indicators, regimes, and technical score."),
    ("news", "News", "planned", "Phase 4", "Event extraction, credibility, and asset mapping."),
    ("onchain", "On-chain", "planned", "Phase 5", "Flows, whale activity, and network metrics."),
    (
        "derivatives",
        "Derivatives",
        "planned",
        "Phase 6",
        "Funding, open interest, and positioning.",
    ),
    (
        "social",
        "Social",
        "deferred",
        "Phase 7",
        "Deferred; attention proxy planned after the Phase 15 gate.",
    ),
    ("macro", "Macro", "planned", "Phase 8", "Rates, inflation, DXY, and risk regimes."),
    (
        "prediction",
        "Prediction",
        "ready",
        "Phase 10",
        "Triple-barrier XGBoost with walk-forward evaluation.",
    ),
    (
        "risk",
        "Risk Engine",
        "active",
        "Phase 11",
        "Composite signals, sizing, exposure, correlation, and kill switch.",
    ),
    (
        "paper",
        "Paper Execution",
        "ready",
        "Phase 12",
        "Manual approvals, simulated fills, stops, and ledger.",
    ),
]


def _clean(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _snapshot_dict(snapshot: MarketSnapshot | None) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    observed_at = snapshot.observed_at
    if observed_at is not None and getattr(observed_at, "tzinfo", None) is None:
        observed_at = observed_at.replace(tzinfo=UTC)
    return {
        "bid": snapshot.bid,
        "ask": snapshot.ask,
        "spread_bps": snapshot.spread_bps,
        "last_price": snapshot.last_price,
        "quote_volume": snapshot.quote_volume,
        "change_24h_pct": snapshot.change_24h_pct,
        "observed_at": observed_at.isoformat()
        if hasattr(observed_at, "isoformat")
        else str(observed_at),
    }


def engine_statuses(
    *,
    ai_configured: bool = False,
    obsidian_configured: bool = False,
    news_active: bool = False,
    derivatives_active: bool = False,
    onchain_active: bool = False,
    macro_active: bool = False,
    prediction_active: bool = False,
    paper_active: bool = False,
) -> list[dict[str, str]]:
    rows = [
        {
            "key": key,
            "name": name,
            "status": status,
            "phase": phase,
            "detail": detail,
        }
        for key, name, status, phase, detail in ENGINE_DEFINITIONS
    ]
    for row in rows:
        if row["key"] == "news":
            row["status"] = "active" if news_active else "ready"
            row["detail"] = (
                "Free RSS ingestion, dedupe, asset mapping, taxonomy, and optional AI analysis."
                if news_active
                else "RSS adapter ready; no recent events stored."
            )
        if row["key"] == "derivatives":
            row["status"] = "active" if derivatives_active else "ready"
            row["detail"] = (
                "Binance public funding, open interest, and positioning; no paid provider."
                if derivatives_active
                else "Binance futures adapter ready; no recent metrics stored."
            )
        if row["key"] == "onchain":
            row["status"] = "active" if onchain_active else "ready"
            row["detail"] = (
                "Free BTC charts and public Ethereum RPC; coverage is marked explicitly."
                if onchain_active
                else "Free on-chain adapters ready; no recent metrics stored."
            )
        if row["key"] == "macro":
            row["status"] = "active" if macro_active else "ready"
            row["detail"] = (
                "Free Yahoo Finance proxies for DXY, S&P 500, and US 10Y."
                if macro_active
                else "Macro adapters ready; no recent observations stored."
            )
        if row["key"] == "prediction":
            row["status"] = "active" if prediction_active else "ready"
            row["detail"] = (
                "Trained model and latest predictions are available."
                if prediction_active
                else "Triple-barrier XGBoost is implemented; train a model to activate."
            )
        if row["key"] == "paper":
            row["status"] = "active" if paper_active else "ready"
            row["detail"] = (
                "Scheduler is recording paper equity and checking stops."
                if paper_active
                else "Paper engine is implemented; no portfolio snapshots yet."
            )
    rows.append(
        {
            "key": "ai_router",
            "name": "AI Router",
            "status": "configured" if ai_configured else "not_configured",
            "phase": "Phase 9",
            "detail": "OpenCode Go / DeepSeek interpretation with budget and provenance.",
        }
    )
    rows.append(
        {
            "key": "obsidian",
            "name": "Obsidian",
            "status": "configured" if obsidian_configured else "not_configured",
            "phase": "Phase 9",
            "detail": "Local research vault connector with event and daily notes.",
        }
    )
    return rows


def market_rows(session: Session, settings: Settings) -> list[dict[str, Any]]:
    """Return the latest technical snapshot with a short-lived in-process cache.

    The dashboard and several intelligence endpoints all need the same 44-asset
    scan. Recomputing hundreds of indicators for every tab switch is wasteful, so
    results are cached per database/timeframe for a few seconds.
    """
    if settings.app.environment == "test":
        return _compute_market_rows(session, settings)
    key = f"{session.get_bind().url}|{settings.analysis.base_timeframe}"
    now = time.monotonic()
    with _MARKET_ROWS_LOCK:
        cached = _MARKET_ROWS_CACHE.get(key)
        if cached is not None and cached[0] > now:
            return copy.deepcopy(cached[1])
    rows = _compute_market_rows(session, settings)
    with _MARKET_ROWS_LOCK:
        _MARKET_ROWS_CACHE[key] = (now + MARKET_ROWS_TTL_SECONDS, rows)
    return copy.deepcopy(rows)


def futures_market_rows(
    session: Session, settings: Settings, *, timeframe: str | None = None
) -> list[dict[str, Any]]:
    """Technical rows for the paper-futures watchlist on a chosen timeframe."""
    if not settings.futures.enabled:
        return []
    requested = timeframe or settings.futures.timeframe
    symbols = set(settings.futures.symbols) or None
    key = (
        f"futures|{session.get_bind().url}|{requested}|"
        f"{','.join(sorted(symbols)) if symbols else 'ALL'}"
    )
    if settings.app.environment == "test":
        return _compute_market_rows(
            session,
            settings,
            timeframe=requested,
            symbols=symbols,
        )
    now = time.monotonic()
    with _MARKET_ROWS_LOCK:
        cached = _MARKET_ROWS_CACHE.get(key)
        if cached is not None and cached[0] > now:
            return copy.deepcopy(cached[1])
    rows = _compute_market_rows(
        session,
        settings,
        timeframe=requested,
        symbols=symbols,
    )
    with _MARKET_ROWS_LOCK:
        _MARKET_ROWS_CACHE[key] = (now + 25.0, rows)
    return copy.deepcopy(rows)


def _compute_market_rows(
    session: Session,
    settings: Settings,
    *,
    timeframe: str | None = None,
    symbols: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Compute the latest technical snapshot for active assets."""
    assets = [asset for asset in get_assets(session) if symbols is None or asset.symbol in symbols]
    snapshots = latest_snapshots(session)
    rows: list[dict[str, Any]] = []
    requested_timeframe = timeframe or settings.analysis.base_timeframe

    for asset in assets:
        frame = load_candles(
            session,
            asset.symbol,
            requested_timeframe,
            limit=MARKET_ROWS_CANDLE_WINDOW,
        )
        actual_timeframe = requested_timeframe
        if frame.empty and requested_timeframe != settings.analysis.base_timeframe:
            frame = load_candles(
                session,
                asset.symbol,
                settings.analysis.base_timeframe,
                limit=MARKET_ROWS_CANDLE_WINDOW,
            )
            actual_timeframe = settings.analysis.base_timeframe
        features = (
            compute_features(frame, settings.analysis.base_timeframe) if not frame.empty else frame
        )
        summary = summarize(features) if not features.empty else summarize(frame)
        snapshot = snapshots.get(asset.symbol)

        price = summary["price"]
        change = summary["change_24h_pct"]
        volume = None
        spread = None
        if snapshot is not None:
            price = snapshot.last_price if snapshot.last_price > 0 else price
            change = snapshot.change_24h_pct if snapshot.change_24h_pct else change
            volume = snapshot.quote_volume
            spread = snapshot.spread_bps
        elif not frame.empty:
            volume = _clean(frame["quote_volume"].tail(24).sum())

        rows.append(
            {
                "symbol": asset.symbol,
                "base": asset.base,
                "quote": asset.quote,
                "rank": asset.rank,
                "exchange": asset.exchange,
                "liquidity_status": asset.liquidity_status,
                "timeframe": actual_timeframe,
                "price": price,
                "change_24h_pct": change,
                "quote_volume": volume,
                "spread_bps": spread,
                "trend_regime": summary["trend_regime"],
                "volatility_regime": summary["volatility_regime"],
                "technical_score": summary["technical_score"],
                "atr_pct": summary["atr_pct"],
                "bias": summary["bias"],
                "last_candle": summary["last_candle"],
            }
        )
    return rows


def candle_points(
    session: Session,
    settings: Settings,
    symbol: str,
    timeframe: str,
    *,
    limit: int = 300,
) -> list[dict[str, Any]]:
    """Return chart points with a warm-up window for indicators."""
    frame = load_candles(session, symbol, timeframe, limit=limit + 250)
    if frame.empty:
        return []
    features = compute_features(frame, timeframe).tail(limit)
    points: list[dict[str, Any]] = []
    for row in features.itertuples(index=False):
        points.append(
            {
                "time": pd.Timestamp(row.open_time).isoformat(),
                "open": float(row.open),
                "high": float(row.high),
                "low": float(row.low),
                "close": float(row.close),
                "volume": float(row.volume),
                "ema_20": _clean(row.ema_20),
                "ema_50": _clean(row.ema_50),
                "ema_200": _clean(row.ema_200),
                "rsi_14": _clean(row.rsi_14),
                "atr_pct": _clean(row.atr_pct),
                "trend_regime": str(row.trend_regime),
                "volatility_regime": str(row.volatility_regime),
            }
        )
    return points


def asset_detail(
    session: Session, settings: Settings, symbol: str
) -> tuple[Asset, dict[str, Any], dict[str, Any] | None] | None:
    asset = session.query(Asset).filter(Asset.symbol == symbol).one_or_none()
    if asset is None:
        return None
    frame = load_candles(session, symbol, settings.analysis.base_timeframe, limit=500)
    summary = (
        summarize(compute_features(frame, settings.analysis.base_timeframe))
        if not frame.empty
        else summarize(frame)
    )
    snapshot = latest_snapshots(session).get(symbol)
    return asset, summary, _snapshot_dict(snapshot)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if getattr(value, "tzinfo", None) is None and hasattr(value, "replace"):
        value = value.replace(tzinfo=UTC)
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _news_assets(session: Session, event_ids: list[str]) -> dict[str, list[str]]:
    if not event_ids:
        return {}
    rows = session.scalars(
        select(NewsEventAsset).where(NewsEventAsset.event_id.in_(event_ids))
    ).all()
    mapped: dict[str, list[str]] = {}
    for row in rows:
        mapped.setdefault(row.event_id, []).append(row.asset)
    return {key: sorted(value) for key, value in mapped.items()}


def _news_row(event: NewsEvent, assets: list[str]) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "source": event.source,
        "source_tier": event.source_tier,
        "title": event.title,
        "url": event.url,
        "published_at": _iso(event.published_at) or "",
        "collected_at": _iso(event.collected_at) or "",
        "category": event.category,
        "credibility": event.credibility,
        "direction": event.direction,
        "impact_horizon": event.impact_horizon,
        "confidence": event.confidence,
        "is_high_impact": event.is_high_impact,
        "assets": assets,
        "cluster_id": event.cluster_id,
        "analysis_status": event.analysis_status,
        "model": event.model,
        "language_hint": detect_language(f"{event.title} {event.summary}"),
        "has_translation": bool(event.translation_json),
    }


def news_rows(
    session: Session,
    *,
    limit: int = 50,
    asset: str | None = None,
    category: str | None = None,
    direction: str | None = None,
    high_impact: bool | None = None,
) -> list[dict[str, Any]]:
    stmt = select(NewsEvent)
    if asset:
        stmt = stmt.join(NewsEventAsset, NewsEventAsset.event_id == NewsEvent.event_id).where(
            NewsEventAsset.asset == asset.upper()
        )
        stmt = stmt.distinct()
    if category:
        stmt = stmt.where(NewsEvent.category == category.lower())
    if direction:
        stmt = stmt.where(NewsEvent.direction == direction.lower())
    if high_impact is not None:
        stmt = stmt.where(NewsEvent.is_high_impact.is_(high_impact))
    stmt = stmt.order_by(NewsEvent.published_at.desc()).limit(limit)
    events = list(session.scalars(stmt).all())
    asset_map = _news_assets(session, [event.event_id for event in events])
    return [_news_row(event, asset_map.get(event.event_id, [])) for event in events]


def news_detail(session: Session, event_id: str) -> dict[str, Any] | None:
    event = session.get(NewsEvent, event_id)
    if event is None:
        return None
    assets = _news_assets(session, [event_id]).get(event_id, [])
    row = _news_row(event, assets)
    analysis = None
    if event.analysis_json:
        try:
            analysis = json.loads(event.analysis_json)
        except (TypeError, ValueError):
            analysis = None
    translation = None
    if event.translation_json:
        try:
            translation = json.loads(event.translation_json)
        except (TypeError, ValueError):
            translation = None
    cluster_members = 1
    if event.cluster_id:
        cluster = session.get(NewsCluster, event.cluster_id)
        if cluster is not None:
            cluster_members = cluster.member_count
    row.update(
        {
            "summary": event.summary,
            "analysis": analysis,
            "translation": translation,
            "prompt_version": event.prompt_version,
            "cluster_members": cluster_members,
        }
    )
    return row


def news_count(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(NewsEvent)) or 0)


def news_intelligence(session: Session, settings: Settings) -> dict[str, Any]:
    total = news_count(session)
    high_impact = int(
        session.scalar(
            select(func.count()).select_from(NewsEvent).where(NewsEvent.is_high_impact.is_(True))
        )
        or 0
    )
    categories = {
        str(row[0]): int(row[1])
        for row in session.execute(
            select(NewsEvent.category, func.count()).group_by(NewsEvent.category)
        ).all()
    }
    directions = {
        str(row[0]): int(row[1])
        for row in session.execute(
            select(NewsEvent.direction, func.count()).group_by(NewsEvent.direction)
        ).all()
    }
    engine = next(
        item for item in engine_statuses(news_active=settings.news.enabled) if item["key"] == "news"
    )
    return {
        "as_of": as_of(),
        "engine": engine,
        "total": total,
        "high_impact": high_impact,
        "categories": categories,
        "directions": directions,
        "latest": news_rows(session, limit=8),
    }


def macro_summary(session: Session) -> dict[str, Any]:
    latest = latest_macro(session)
    rows = [
        {
            "series_id": row.series_id,
            "name": row.name,
            "value": row.value,
            "change_1d_pct": row.change_1d_pct,
            "unit": row.unit,
            "provider": row.provider,
            "observed_at": _iso(row.observed_at) or "",
        }
        for row in latest.values()
    ]
    rows.sort(key=lambda item: item["series_id"])
    dxy = next((row for row in rows if row["series_id"] == "dxy"), None)
    spx = next((row for row in rows if row["series_id"] == "spx"), None)
    if dxy and spx:
        if spx["change_1d_pct"] > 0 and dxy["change_1d_pct"] < 0:
            regime = "risk-on"
        elif spx["change_1d_pct"] < 0 and dxy["change_1d_pct"] > 0:
            regime = "risk-off"
        else:
            regime = "mixed"
    else:
        regime = "unknown"
    return {"as_of": as_of(), "count": len(rows), "regime": regime, "rows": rows}


def onchain_summary(session: Session) -> dict[str, Any]:
    latest = latest_onchain(session)
    rows = [
        {
            "asset": row.asset,
            "metric": row.metric,
            "value": row.value,
            "unit": row.unit,
            "provider": row.provider,
            "observed_at": _iso(row.observed_at) or "",
        }
        for row in latest.values()
    ]
    rows.sort(key=lambda item: (item["asset"], item["metric"]))
    return {"as_of": as_of(), "count": len(rows), "rows": rows}


def derivatives_summary(session: Session) -> dict[str, Any]:
    latest = latest_derivatives(session)
    rows = [
        {
            "symbol": row.symbol,
            "funding_rate": row.funding_rate,
            "mark_price": row.mark_price,
            "open_interest": row.open_interest,
            "long_short_ratio": row.long_short_ratio,
            "taker_buy_sell_ratio": row.taker_buy_sell_ratio,
            "observed_at": _iso(row.observed_at) or "",
        }
        for row in latest.values()
    ]
    rows.sort(key=lambda item: abs(item["funding_rate"]), reverse=True)
    funding = [row["funding_rate"] for row in rows]
    breadth = sum(1 for row in rows if row["long_short_ratio"] > 1.0)
    engine = next(
        item
        for item in engine_statuses(derivatives_active=bool(rows))
        if item["key"] == "derivatives"
    )
    return {
        "as_of": as_of(),
        "engine": engine,
        "count": len(rows),
        "average_funding": (sum(funding) / len(funding)) if funding else None,
        "long_short_breadth": breadth,
        "rows": rows,
    }


def market_regime(rows: list[Mapping[str, Any]]) -> dict[str, Any]:
    total = max(1, len(rows))
    trend = Counter(str(row.get("trend_regime", "unknown")) for row in rows)
    volatility = Counter(str(row.get("volatility_regime", "unknown")) for row in rows)
    bull = trend.get("bull", 0) / total * 100
    bear = trend.get("bear", 0) / total * 100
    sideways = trend.get("sideways", 0) / total * 100
    high_vol = (volatility.get("high", 0) + volatility.get("extreme", 0)) / total * 100
    if bull >= 60:
        label = "Bullish breadth"
    elif bear >= 60:
        label = "Bearish breadth"
    elif high_vol >= 50:
        label = "Mixed / elevated volatility"
    else:
        label = "Mixed / selective"
    return {
        "label": label,
        "bull_pct": round(bull, 1),
        "bear_pct": round(bear, 1),
        "sideways_pct": round(sideways, 1),
        "high_volatility_pct": round(high_vol, 1),
    }


def _cached_health_summary(session: Session, settings: Settings) -> dict[str, Any]:
    if settings.app.environment == "test":
        return health_summary(session)
    key = str(session.get_bind().url)
    now = time.monotonic()
    with _HEALTH_SUMMARY_LOCK:
        cached = _HEALTH_SUMMARY_CACHE.get(key)
        if cached is not None and cached[0] > now:
            return copy.deepcopy(cached[1])
    summary = health_summary(session)
    with _HEALTH_SUMMARY_LOCK:
        _HEALTH_SUMMARY_CACHE[key] = (now + _HEALTH_SUMMARY_TTL_SECONDS, summary)
    return copy.deepcopy(summary)


def health(
    session: Session,
    settings: Settings,
    *,
    scheduler_running: bool,
    secrets_configured: bool | None = None,
) -> dict[str, Any]:
    summary = _cached_health_summary(session, settings)
    secrets = get_secrets()
    ai_configured = secrets.has_ai if secrets_configured is None else secrets_configured
    news_events = news_count(session)
    derivatives_metrics = derivatives_count(session)
    onchain_metrics = onchain_count(session)
    macro_series = macro_count(session)
    prediction_active = bool(session.scalar(select(func.count()).select_from(ModelRun)))
    paper_active = bool(session.scalar(select(func.count()).select_from(PortfolioSnapshot)))
    warnings: list[str] = []
    if summary["assets"] == 0:
        warnings.append("No assets in the universe. Run refresh-universe.")
    if summary["candles"] == 0:
        warnings.append("No candles stored. Run the download command.")
    if summary["snapshots"] == 0:
        warnings.append("No market snapshots yet; start the app or refresh tickers.")
    if settings.news.enabled and news_events == 0:
        warnings.append("No news events yet. Run the news cycle.")
    last = summary["latest_snapshot"]
    last_iso = last.isoformat() if hasattr(last, "isoformat") else None
    status = "ok" if summary["assets"] > 0 and summary["candles"] > 0 else "degraded"
    ai_name = "OpenCode Go" if settings.ai.provider == "opencode_go" else "DeepSeek"
    ai_label = (
        "DeepSeek V4.1 Flash 1017"
        if settings.ai.model == "deepseek-v4.1-flash"
        else settings.ai.model
    )
    return {
        "status": status,
        "database": "connected",
        "assets": summary["assets"],
        "candles": summary["candles"],
        "by_timeframe": {
            timeframe: {
                "count": data["count"],
                "first": data["first"],
                "last": data["last"],
            }
            for timeframe, data in summary["by_timeframe"].items()
        },
        "last_update": last_iso,
        "scheduler_running": scheduler_running,
        "providers": [
            {
                "name": "Binance public REST",
                "configured": True,
                "status": "available" if summary["snapshots"] else "no_data",
                "detail": "Public candles and tickers; no trading keys.",
            },
            {
                "name": "cryptocurrency.cv RSS",
                "configured": settings.news.enabled,
                "status": "available" if news_events else "no_data",
                "detail": "Free RSS; no paid news API.",
            },
            {
                "name": "Binance Futures public",
                "configured": True,
                "status": "available" if derivatives_metrics else "no_data",
                "detail": "Public funding, open interest, and positioning.",
            },
            {
                "name": "On-chain free providers",
                "configured": True,
                "status": "available" if onchain_metrics else "no_data",
                "detail": "blockchain.info BTC charts + public Ethereum RPC.",
            },
            {
                "name": "Yahoo Finance public",
                "configured": settings.macro.enabled,
                "status": "available" if macro_series else "no_data",
                "detail": "DXY, S&P 500, and US 10Y proxies; no paid feed.",
            },
            {
                "name": ai_name,
                "configured": bool(ai_configured),
                "status": "configured" if ai_configured else "not_configured",
                "detail": (
                    f"{ai_label} | ID {settings.ai.model} | "
                    f"reasoning effort {settings.ai.variant or 'default'}."
                ),
            },
            {
                "name": "Obsidian Local REST API",
                "configured": secrets.has_obsidian,
                "status": "configured" if secrets.has_obsidian else "not_configured",
                "detail": "Event notes and daily research reports via loopback REST.",
            },
        ],
        "engines": engine_statuses(
            ai_configured=bool(ai_configured),
            obsidian_configured=secrets.has_obsidian,
            news_active=bool(news_events),
            derivatives_active=bool(derivatives_metrics),
            onchain_active=bool(onchain_metrics),
            macro_active=bool(macro_series),
            prediction_active=prediction_active,
            paper_active=paper_active,
        ),
        "warnings": warnings,
        "news_events": news_events,
        "derivatives_metrics": derivatives_metrics,
        "onchain_metrics": onchain_metrics,
        "macro_series": macro_series,
    }


def event_rows(session: Session, limit: int = 50) -> list[dict[str, Any]]:
    rows = []
    for event in recent_events(session, limit):
        timestamp = event.timestamp
        if timestamp is not None and getattr(timestamp, "tzinfo", None) is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        rows.append(
            {
                "component": event.component,
                "severity": event.severity,
                "event_type": event.event_type,
                "message": event.message,
                "timestamp": timestamp.isoformat()
                if hasattr(timestamp, "isoformat")
                else str(timestamp),
            }
        )
    return rows


def meta(settings: Settings) -> dict[str, Any]:
    return {
        "app": settings.app.name,
        "version": __version__,
        "phase": PHASE,
        "paper_mode": settings.trading.mode == "paper",
        "timeframes": settings.analysis.timeframes,
        "base_timeframe": settings.analysis.base_timeframe,
        "horizons": settings.analysis.horizons,
        "feature_version": settings.analysis.feature_version,
        "docs": "/docs",
        "dashboard": settings.app.dashboard_origin,
    }


def as_of() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
