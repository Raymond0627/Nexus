export interface EngineStatus {
  key: string;
  name: string;
  status: string;
  phase: string;
  detail: string;
}

export interface ProviderStatus {
  name: string;
  configured: boolean;
  status: string;
  detail: string;
}

export interface TimeframeHealth {
  count: number;
  first: string | null;
  last: string | null;
}

export interface SystemHealth {
  status: string;
  database: string;
  assets: number;
  candles: number;
  by_timeframe: Record<string, TimeframeHealth>;
  last_update: string | null;
  scheduler_running: boolean;
  providers: ProviderStatus[];
  engines: EngineStatus[];
  warnings: string[];
  news_events: number;
  derivatives_metrics: number;
  onchain_metrics: number;
  macro_series: number;
}

export interface MarketRow {
  symbol: string;
  base: string;
  quote: string;
  rank: number;
  exchange: string;
  liquidity_status: string;
  price: number | null;
  change_24h_pct: number | null;
  quote_volume: number | null;
  spread_bps: number | null;
  trend_regime: string;
  volatility_regime: string;
  technical_score: number | null;
  bias: string;
  last_candle: string | null;
}

export interface MarketsResponse {
  as_of: string;
  count: number;
  rows: MarketRow[];
}

export interface TechnicalSummary {
  price: number | null;
  change_24h_pct: number | null;
  technical_score: number | null;
  bias: string;
  trend_regime: string;
  volatility_regime: string;
  rsi_14: number | null;
  macd_hist: number | null;
  atr_pct: number | null;
  adx_14: number | null;
  volume_zscore_20: number | null;
  last_candle: string | null;
  bars: number;
}

export interface SnapshotRow {
  bid: number;
  ask: number;
  spread_bps: number;
  last_price: number;
  quote_volume: number;
  change_24h_pct: number;
  observed_at: string;
}

export interface AssetDetailResponse {
  symbol: string;
  base: string;
  quote: string;
  rank: number;
  exchange: string;
  liquidity_status: string;
  summary: TechnicalSummary;
  snapshot: SnapshotRow | null;
  timeframes: string[];
}

export interface CandlePoint {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  ema_20: number | null;
  ema_50: number | null;
  ema_200: number | null;
  rsi_14: number | null;
  atr_pct: number | null;
  trend_regime: string;
  volatility_regime: string;
}

export interface CandlesResponse {
  symbol: string;
  timeframe: string;
  count: number;
  points: CandlePoint[];
}

export interface EventRow {
  component: string;
  severity: string;
  event_type: string;
  message: string;
  timestamp: string;
}

export interface MarketRegime {
  label: string;
  bull_pct: number;
  bear_pct: number;
  sideways_pct: number;
  high_volatility_pct: number;
}

export interface AccountSummary {
  paper_mode: boolean;
  starting_balance: number;
  equity: number;
  today_pnl_pct: number;
  open_positions: number;
  max_open_positions: number;
  max_drawdown_pct: number;
  manual_approval_required: boolean;
}

export interface Integrations {
  deepseek_configured: boolean;
  obsidian_configured: boolean;
  ai_enabled: boolean;
  obsidian_enabled: boolean;
}

export interface OverviewResponse {
  as_of: string;
  account: AccountSummary;
  regime: MarketRegime;
  opportunities: MarketRow[];
  engines: EngineStatus[];
  health: SystemHealth;
  recent_events: EventRow[];
  latest_news: NewsRow[];
  news_count: number;
  integrations: Integrations;
}

export interface NewsRow {
  event_id: string;
  source: string;
  source_tier: string;
  title: string;
  url: string;
  published_at: string;
  collected_at: string;
  category: string;
  credibility: number;
  direction: string;
  impact_horizon: string;
  confidence: number;
  is_high_impact: boolean;
  assets: string[];
  cluster_id: string | null;
  analysis_status: string;
  model: string | null;
}

export interface NewsListResponse {
  as_of: string;
  count: number;
  rows: NewsRow[];
}

export interface NewsDetail extends NewsRow {
  summary: string;
  analysis: Record<string, unknown> | null;
  prompt_version: string | null;
  cluster_members: number;
}

export interface NewsIntelligenceResponse {
  as_of: string;
  engine: EngineStatus;
  total: number;
  high_impact: number;
  categories: Record<string, number>;
  directions: Record<string, number>;
  latest: NewsRow[];
}

export interface DerivativesRow {
  symbol: string;
  funding_rate: number;
  mark_price: number;
  open_interest: number;
  long_short_ratio: number;
  taker_buy_sell_ratio: number;
  observed_at: string;
}

export interface DerivativesResponse {
  as_of: string;
  count: number;
  average_funding: number | null;
  long_short_breadth: number;
  rows: DerivativesRow[];
}

export interface OnchainRow {
  asset: string;
  metric: string;
  value: number;
  unit: string;
  provider: string;
  observed_at: string;
}

export interface OnchainResponse {
  as_of: string;
  count: number;
  rows: OnchainRow[];
}

export interface MacroRow {
  series_id: string;
  name: string;
  value: number;
  change_1d_pct: number;
  unit: string;
  provider: string;
  observed_at: string;
}

export interface MacroResponse {
  as_of: string;
  count: number;
  regime: string;
  rows: MacroRow[];
}

export interface TechnicalIntelligenceResponse {
  as_of: string;
  engine: EngineStatus;
  trend_counts: Record<string, number>;
  volatility_counts: Record<string, number>;
  top_opportunities: MarketRow[];
  weak_assets: MarketRow[];
}

export interface TechnicalIntelligenceResponse {
  as_of: string;
  engine: EngineStatus;
  trend_counts: Record<string, number>;
  volatility_counts: Record<string, number>;
  top_opportunities: MarketRow[];
  weak_assets: MarketRow[];
}

export interface MetaResponse {
  app: string;
  version: string;
  phase: string;
  paper_mode: boolean;
  timeframes: string[];
  base_timeframe: string;
  horizons: string[];
  feature_version: string;
  docs: string;
  dashboard: string;
}
