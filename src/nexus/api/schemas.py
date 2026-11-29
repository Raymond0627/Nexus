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
    language_hint: str = "en"
    has_translation: bool = False


class NewsDetailResponse(NewsRow):
    summary: str
    analysis: dict | None = None
    translation: dict | None = None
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


class PredictionRow(BaseModel):
    asset: str
    timeframe: str
    horizon: str
    probability: float
    side: str
    threshold: float
    feature_timestamp: str
    predicted_at: str


class ModelInfo(BaseModel):
    version: str
    dataset_version: str
    model_type: str
    horizon_candles: int
    threshold: float
    train_rows: int
    test_rows: int
    metrics: dict
    calibration: list[dict]
    features: list[str] = Field(default_factory=list)
    feature_count: int = 0
    created_at: str


class PredictionsResponse(BaseModel):
    as_of: str
    model: ModelInfo | None
    count: int
    rows: list[PredictionRow]


class PaperOrderRequest(BaseModel):
    symbol: str
    stake: float
    stop_price: float | None = None


class PaperOrderRow(BaseModel):
    id: int
    symbol: str
    side: str
    stake_amount: float
    status: str
    requested_price: float
    fill_price: float | None = None
    stop_price: float | None = None
    fee: float = 0.0
    created_at: str
    rejection_reason: str | None = None


class PaperPositionRow(BaseModel):
    id: int
    symbol: str
    quantity: float
    entry_price: float
    current_price: float
    stake_amount: float
    stop_price: float | None = None
    unrealized_pnl: float
    entry_time: str


class PaperAccountResponse(BaseModel):
    cash: float
    equity: float
    exposure: float
    realized_pnl: float
    unrealized_pnl: float
    fees_paid: float = 0.0
    today_pnl_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    open_positions: int
    max_open_positions: int
    starting_balance: float
    daily_loss_limit_pct: float
    max_total_exposure_pct: float = 75.0
    positions: list[PaperPositionRow]
    orders: list[PaperOrderRow]
    equity_curve: list[dict]


class PaperActionResponse(BaseModel):
    ok: bool
    message: str
    account: PaperAccountResponse


class SignalRow(BaseModel):
    symbol: str
    base: str
    price: float
    side: str
    composite: float
    conviction: float
    technical_score: float | None = None
    prediction_probability: float | None = None
    p_long: float | None = None
    p_short: float | None = None
    p_neutral: float | None = None
    model_direction: str | None = None
    news_score: float | None = None
    derivatives_score: float | None = None
    macro_regime: str
    stake: float
    stop_price: float
    stop_distance_pct: float
    reasons: list[str]
    blockers: list[str]
    tradeable: bool


class RiskCheck(BaseModel):
    key: str
    label: str
    status: str
    detail: str


class RiskStatusResponse(BaseModel):
    as_of: str
    kill_switch_active: bool
    kill_switch_path: str
    checks: list[RiskCheck]
    account: dict
    limits: dict
    open_symbols: list[str]


class KillSwitchRequest(BaseModel):
    active: bool


class KillSwitchResponse(BaseModel):
    as_of: str
    active: bool
    path: str
    message: str


class SignalOrderRequest(BaseModel):
    symbol: str


class SignalsResponse(BaseModel):
    as_of: str
    count: int
    long_count: int
    tradeable_count: int
    regime: str
    checks: list[RiskCheck]
    account: dict
    rows: list[SignalRow]


class ResearchPreviewResponse(BaseModel):
    as_of: str
    obsidian_configured: bool
    vault: str
    base_url: str
    note_path: str
    markdown: str


class ObservationResponse(BaseModel):
    started: bool
    started_at: str | None
    required_days: int
    elapsed_days: float
    remaining_days: float
    complete: bool
    snapshots: int
    latest_snapshot: str | None
    note: str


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


class FuturesMarketQuote(BaseModel):
    symbol: str
    mark_price: float
    index_price: float
    funding_rate: float
    next_funding_time: str | None = None
    updated_at: str
    age_seconds: float
    change_24h_pct: float = 0.0
    quote_volume: float = 0.0


class FuturesMarketResponse(BaseModel):
    as_of: str
    count: int
    quotes: list[FuturesMarketQuote]


class FuturesOrderBookResponse(BaseModel):
    as_of: str
    symbol: str
    bids: list[list[float]]
    asks: list[list[float]]
    spread: float
    updated_at: str
    error: str | None = None


class FuturesTick(BaseModel):
    time: str
    price: float


class FuturesTicksResponse(BaseModel):
    as_of: str
    symbol: str
    count: int
    ticks: list[FuturesTick]


class FuturesOrderRequest(BaseModel):
    symbol: str
    side: str
    margin: float = Field(gt=0)
    leverage: float = Field(default=3.0, ge=1, le=30)
    stop_price: float | None = None
    take_profit_price: float | None = None


class FuturesOrderRow(BaseModel):
    id: int
    symbol: str
    side: str
    margin: float
    leverage: float
    notional: float
    status: str
    requested_price: float
    fill_price: float | None = None
    stop_price: float | None = None
    take_profit_price: float | None = None
    fee: float = 0.0
    created_at: str
    rejection_reason: str | None = None


class FuturesPositionRow(BaseModel):
    id: int
    symbol: str
    side: str
    quantity: float
    entry_price: float
    mark_price: float
    notional: float
    margin: float
    leverage: float
    liquidation_price: float
    stop_price: float | None = None
    take_profit_price: float | None = None
    unrealized_pnl: float
    roe_pct: float
    maintenance_margin: float
    margin_ratio_pct: float
    funding_accrued: float
    liquidation_distance_pct: float
    mark_updated_at: str | None = None
    entry_time: str


class FuturesAccountResponse(BaseModel):
    cash: float
    equity: float
    available_margin: float
    margin_used: float
    unrealized_pnl: float
    realized_pnl: float
    fees_paid: float
    funding_paid: float
    today_pnl_pct: float
    max_drawdown_pct: float
    open_positions: int
    max_positions: int
    starting_balance: float
    max_leverage: float
    default_leverage: float
    taker_fee_pct: float
    daily_loss_limit_pct: float
    positions: list[FuturesPositionRow]
    orders: list[FuturesOrderRow]
    equity_curve: list[dict]


class FuturesActionResponse(BaseModel):
    ok: bool
    message: str
    account: FuturesAccountResponse


class FuturesSignalRow(BaseModel):
    symbol: str
    base: str
    timeframe: str
    price: float
    side: str
    composite: float
    conviction: float
    technical_score: float | None = None
    prediction_probability: float | None = None
    p_long: float | None = None
    p_short: float | None = None
    p_neutral: float | None = None
    model_direction: str | None = None
    news_score: float | None = None
    derivatives_score: float | None = None
    macro_regime: str
    margin: float
    leverage: float
    notional: float
    stop_price: float
    take_profit_price: float
    stop_distance_pct: float
    reasons: list[str]
    blockers: list[str]
    tradeable: bool


class FuturesSignalsResponse(BaseModel):
    as_of: str
    timeframe: str
    count: int
    long_count: int
    short_count: int
    tradeable_count: int
    checks: list[RiskCheck]
    account: dict
    rows: list[FuturesSignalRow]


class FuturesRiskResponse(BaseModel):
    as_of: str
    kill_switch_active: bool
    checks: list[RiskCheck]
    account: dict
    open_symbols: list[str]
    limits: dict


class DirectionalPredictionRow(BaseModel):
    asset: str
    p_long: float
    p_short: float
    p_neutral: float
    direction: str
    confidence: float
    feature_timestamp: str
    predicted_at: str


class DirectionalModelInfo(BaseModel):
    version: str
    dataset_version: str
    horizon_candles: int
    barrier_pct: float
    train_rows: int
    test_rows: int
    metrics: dict
    created_at: str


class DirectionalResponse(BaseModel):
    as_of: str
    model: DirectionalModelInfo | None
    count: int
    rows: list[DirectionalPredictionRow]


class BotPositionRow(BaseModel):
    id: int
    bracket_id: str = ""
    entry_mode: str = "taker"
    exit_mode: str = ""
    symbol: str
    side: str
    quantity: float
    entry_price: float
    mark_price: float
    margin: float
    leverage: float
    stop_price: float
    take_profit_price: float
    liquidation_price: float
    unrealized_pnl: float
    entry_time: str
    time_stop_at: str
    confidence: float
    exit_reason: str = ""
    funding_paid: float = 0.0
    ev_net_edge_pct: float = 0.0
    ev_cost_pct: float = 0.0
    ev_tp_cost_multiple: float = 0.0
    ev_reason: str = ""
    reason: str


class BotDecisionRow(BaseModel):
    symbol: str
    action: str
    confidence: float
    reason: str
    created_at: str


class BotSummary(BaseModel):
    key: str
    name: str
    strategy: str
    model_version: str | None
    enabled: bool
    timeframe: str = "1m"
    plan: dict = {}
    last_scan_at: str | None = None
    last_signal_count: int = 0
    best_technical: dict | None = None
    required_probability_long: float = 0.0
    starting_balance: float
    equity: float
    cash: float
    available_margin: float
    margin_used: float
    unrealized_pnl: float
    realized_pnl: float
    fees_paid: float
    funding_paid: float
    net_profit: float
    return_pct: float
    max_drawdown_pct: float
    trades: int
    wins: int
    losses: int
    win_rate: float
    profit_factor: float | None = None
    average_win: float
    average_loss: float
    today_pnl: float = 0.0
    today_trades: int = 0
    average_fee: float = 0.0
    break_even_win_rate: float = 0.0
    ev_accepted: int = 0
    ev_rejected: int = 0
    maker_fill_rate: float = 0.0
    maker_tp_rate: float = 0.0
    open_positions: list[BotPositionRow]
    decisions: list[BotDecisionRow]
    equity_curve: list[dict]


class BotsResponse(BaseModel):
    as_of: str
    count: int
    bots: list[BotSummary]


class BotToggleResponse(BaseModel):
    ok: bool
    message: str
    bot: dict


class BotConfigRequest(BaseModel):
    timeframe: str


class BotConfigResponse(BaseModel):
    ok: bool
    message: str
    bot: dict
