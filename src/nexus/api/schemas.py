"""Typed API response schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class EngineStatus(BaseModel):
    key: str
    name: str
    status: str
    phase: str
    detail: str


class ProviderStatus(BaseModel):
    name: str
    configured: bool
    status: str
    detail: str


class TimeframeHealth(BaseModel):
    count: int
    first: str | None = None
    last: str | None = None


class SystemHealth(BaseModel):
    status: str
    database: str
    assets: int
    candles: int
    by_timeframe: dict[str, TimeframeHealth]
    last_update: str | None
    scheduler_running: bool
    providers: list[ProviderStatus]
    engines: list[EngineStatus]
    warnings: list[str]
    news_events: int = 0
    derivatives_metrics: int = 0
    onchain_metrics: int = 0
    macro_series: int = 0


class MarketRow(BaseModel):
    symbol: str
    base: str
    quote: str
    rank: int
    exchange: str
    liquidity_status: str
    price: float | None
    change_24h_pct: float | None
    quote_volume: float | None
    spread_bps: float | None
    trend_regime: str
    volatility_regime: str
    technical_score: float | None
    bias: str
    last_candle: str | None


class MarketsResponse(BaseModel):
    as_of: str
    count: int
    rows: list[MarketRow]


class TechnicalSummary(BaseModel):
    price: float | None
    change_24h_pct: float | None
    technical_score: float | None
    bias: str
    trend_regime: str
    volatility_regime: str
    rsi_14: float | None
    macd_hist: float | None
    atr_pct: float | None
    adx_14: float | None
    volume_zscore_20: float | None
    last_candle: str | None
    bars: int


class SnapshotRow(BaseModel):
    bid: float
    ask: float
    spread_bps: float
    last_price: float
    quote_volume: float
    change_24h_pct: float
    observed_at: str


class AssetDetailResponse(BaseModel):
    symbol: str
    base: str
    quote: str
    rank: int
    exchange: str
    liquidity_status: str
    summary: TechnicalSummary
    snapshot: SnapshotRow | None
    timeframes: list[str]


class CandlePoint(BaseModel):
    time: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    ema_20: float | None = None
    ema_50: float | None = None
    ema_200: float | None = None
    rsi_14: float | None = None
    atr_pct: float | None = None
    trend_regime: str = "unknown"
    volatility_regime: str = "unknown"


class CandlesResponse(BaseModel):
    symbol: str
    timeframe: str
    count: int
    points: list[CandlePoint]


class EventRow(BaseModel):
    component: str
    severity: str
    event_type: str
    message: str
    timestamp: str


class NewsRow(BaseModel):
    event_id: str
    source: str
    source_tier: str
    title: str
    url: str
    published_at: str
    collected_at: str
    category: str
    credibility: float
    direction: str
    impact_horizon: str
    confidence: float
    is_high_impact: bool
    assets: list[str]
    cluster_id: str | None = None
    analysis_status: str
    model: str | None = None


class NewsDetailResponse(NewsRow):
    summary: str
    analysis: dict | None = None
    prompt_version: str | None = None
    cluster_members: int = 1


class NewsListResponse(BaseModel):
    as_of: str
    count: int
    rows: list[NewsRow]


class NewsIntelligenceResponse(BaseModel):
    as_of: str
    engine: EngineStatus
    total: int
    high_impact: int
    categories: dict[str, int]
    directions: dict[str, int]
    latest: list[NewsRow]


class DerivativesRow(BaseModel):
    symbol: str
    funding_rate: float
    mark_price: float
    open_interest: float
    long_short_ratio: float
    taker_buy_sell_ratio: float
    observed_at: str


class DerivativesResponse(BaseModel):
    as_of: str
    count: int
    average_funding: float | None
    long_short_breadth: int
    rows: list[DerivativesRow]


class OnchainRow(BaseModel):
    asset: str
    metric: str
    value: float
    unit: str
    provider: str
    observed_at: str


class OnchainResponse(BaseModel):
    as_of: str
    count: int
    rows: list[OnchainRow]


class MacroRow(BaseModel):
    series_id: str
    name: str
    value: float
    change_1d_pct: float
    unit: str
    provider: str
    observed_at: str


class MacroResponse(BaseModel):
    as_of: str
    count: int
    regime: str
    rows: list[MacroRow]


class MarketRegime(BaseModel):
    label: str
    bull_pct: float
    bear_pct: float
    sideways_pct: float
    high_volatility_pct: float


class AccountSummary(BaseModel):
    paper_mode: bool = True
    starting_balance: float
    equity: float
    today_pnl_pct: float
    open_positions: int
    max_open_positions: int
    max_drawdown_pct: float
    manual_approval_required: bool


class Integrations(BaseModel):
    deepseek_configured: bool
    obsidian_configured: bool
    ai_enabled: bool
    obsidian_enabled: bool


class OverviewResponse(BaseModel):
    as_of: str
    account: AccountSummary
    regime: MarketRegime
    opportunities: list[MarketRow]
    engines: list[EngineStatus]
    health: SystemHealth
    recent_events: list[EventRow]
    latest_news: list[NewsRow] = Field(default_factory=list)
    news_count: int = 0
    integrations: Integrations


class TechnicalIntelligenceResponse(BaseModel):
    as_of: str
    engine: EngineStatus
    trend_counts: dict[str, int]
    volatility_counts: dict[str, int]
    top_opportunities: list[MarketRow]
    weak_assets: list[MarketRow]


class MetaResponse(BaseModel):
    app: str
    version: str
    phase: str
    paper_mode: bool
    timeframes: list[str]
    base_timeframe: str
    horizons: list[str]
    feature_version: str
    docs: str = "/docs"
    dashboard: str = Field(default="http://127.0.0.1:5173")
