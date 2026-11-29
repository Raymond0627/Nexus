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
  atr_pct?: number | null;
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
  language_hint: string;
  has_translation: boolean;
}

export interface NewsListResponse {
  as_of: string;
  count: number;
  rows: NewsRow[];
}

export interface NewsDetail extends NewsRow {
  summary: string;
  analysis: Record<string, unknown> | null;
  translation: Record<string, unknown> | null;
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

export interface PredictionRow {
  asset: string;
  timeframe: string;
  horizon: string;
  probability: number;
  side: string;
  threshold: number;
  feature_timestamp: string;
  predicted_at: string;
}

export interface ModelInfo {
  version: string;
  dataset_version: string;
  model_type: string;
  horizon_candles: number;
  threshold: number;
  train_rows: number;
  test_rows: number;
  metrics: Record<string, unknown>;
  calibration: Array<Record<string, number>>;
  features: string[];
  feature_count: number;
  created_at: string;
}

export interface PredictionsResponse {
  as_of: string;
  model: ModelInfo | null;
  count: number;
  rows: PredictionRow[];
}

export interface PaperOrderRow {
  id: number;
  symbol: string;
  side: string;
  stake_amount: number;
  status: string;
  requested_price: number;
  fill_price: number | null;
  stop_price: number | null;
  fee: number;
  created_at: string;
  rejection_reason: string | null;
}

export interface PaperPositionRow {
  id: number;
  symbol: string;
  quantity: number;
  entry_price: number;
  current_price: number;
  stake_amount: number;
  stop_price: number | null;
  unrealized_pnl: number;
  entry_time: string;
}

export interface EquityPoint {
  time: string;
  equity: number;
  drawdown: number;
}

export interface PaperAccount {
  cash: number;
  equity: number;
  exposure: number;
  realized_pnl: number;
  unrealized_pnl: number;
  fees_paid: number;
  today_pnl_pct: number;
  max_drawdown_pct: number;
  open_positions: number;
  max_open_positions: number;
  starting_balance: number;
  daily_loss_limit_pct: number;
  max_total_exposure_pct: number;
  positions: PaperPositionRow[];
  orders: PaperOrderRow[];
  equity_curve: EquityPoint[];
}

export interface PaperActionResponse {
  ok: boolean;
  message: string;
  account: PaperAccount;
}

export interface SignalRow {
  symbol: string;
  base: string;
  price: number;
  side: string;
  composite: number;
  conviction: number;
  technical_score: number | null;
  prediction_probability: number | null;
  p_long?: number | null;
  p_short?: number | null;
  p_neutral?: number | null;
  model_direction?: string | null;
  news_score: number | null;
  derivatives_score: number | null;
  macro_regime: string;
  stake: number;
  stop_price: number;
  stop_distance_pct: number;
  reasons: string[];
  blockers: string[];
  tradeable: boolean;
}

export interface RiskCheck {
  key: string;
  label: string;
  status: string;
  detail: string;
}

export interface SignalsResponse {
  as_of: string;
  count: number;
  long_count: number;
  tradeable_count: number;
  regime: string;
  checks: RiskCheck[];
  account: Record<string, number | string>;
  rows: SignalRow[];
}

export interface RiskStatusResponse {
  as_of: string;
  kill_switch_active: boolean;
  kill_switch_path: string;
  checks: RiskCheck[];
  account: Record<string, number | string>;
  limits: Record<string, number>;
  open_symbols: string[];
}

export interface KillSwitchResponse {
  as_of: string;
  active: boolean;
  path: string;
  message: string;
}

export interface ResearchPreviewResponse {
  as_of: string;
  obsidian_configured: boolean;
  vault: string;
  base_url: string;
  note_path: string;
  markdown: string;
}

export interface ObservationResponse {
  started: boolean;
  started_at: string | null;
  required_days: number;
  elapsed_days: number;
  remaining_days: number;
  complete: boolean;
  snapshots: number;
  latest_snapshot: string | null;
  note: string;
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

export interface FuturesQuote {
  symbol: string;
  mark_price: number;
  index_price: number;
  funding_rate: number;
  next_funding_time: string | null;
  updated_at: string;
  age_seconds: number;
  change_24h_pct: number;
  quote_volume: number;
}

export interface FuturesOrderBookResponse {
  as_of: string;
  symbol: string;
  bids: number[][];
  asks: number[][];
  spread: number;
  updated_at: string;
  error: string | null;
}

export interface FuturesTick {
  time: string;
  price: number;
}

export interface FuturesTicksResponse {
  as_of: string;
  symbol: string;
  count: number;
  ticks: FuturesTick[];
}

export interface FuturesMarketResponse {
  as_of: string;
  count: number;
  quotes: FuturesQuote[];
}

export interface FuturesOrderRow {
  id: number;
  symbol: string;
  side: string;
  margin: number;
  leverage: number;
  notional: number;
  status: string;
  requested_price: number;
  fill_price: number | null;
  stop_price: number | null;
  take_profit_price: number | null;
  fee: number;
  created_at: string;
  rejection_reason: string | null;
}

export interface FuturesPositionRow {
  id: number;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  mark_price: number;
  notional: number;
  margin: number;
  leverage: number;
  liquidation_price: number;
  stop_price: number | null;
  take_profit_price: number | null;
  unrealized_pnl: number;
  roe_pct: number;
  maintenance_margin: number;
  margin_ratio_pct: number;
  funding_accrued: number;
  liquidation_distance_pct: number;
  mark_updated_at: string | null;
  entry_time: string;
}

export interface FuturesAccount {
  cash: number;
  equity: number;
  available_margin: number;
  margin_used: number;
  unrealized_pnl: number;
  realized_pnl: number;
  fees_paid: number;
  funding_paid: number;
  today_pnl_pct: number;
  max_drawdown_pct: number;
  open_positions: number;
  max_positions: number;
  starting_balance: number;
  max_leverage: number;
  default_leverage: number;
  taker_fee_pct: number;
  daily_loss_limit_pct: number;
  positions: FuturesPositionRow[];
  orders: FuturesOrderRow[];
  equity_curve: EquityPoint[];
}

export interface FuturesActionResponse {
  ok: boolean;
  message: string;
  account: FuturesAccount;
}

export interface FuturesSignalRow {
  symbol: string;
  base: string;
  timeframe: string;
  price: number;
  side: string;
  composite: number;
  conviction: number;
  technical_score: number | null;
  prediction_probability: number | null;
  p_long?: number | null;
  p_short?: number | null;
  p_neutral?: number | null;
  model_direction?: string | null;
  news_score: number | null;
  derivatives_score: number | null;
  macro_regime: string;
  margin: number;
  leverage: number;
  notional: number;
  stop_price: number;
  take_profit_price: number;
  stop_distance_pct: number;
  reasons: string[];
  blockers: string[];
  tradeable: boolean;
}

export interface FuturesSignalsResponse {
  as_of: string;
  timeframe: string;
  count: number;
  long_count: number;
  short_count: number;
  tradeable_count: number;
  checks: RiskCheck[];
  account: Record<string, number | string>;
  rows: FuturesSignalRow[];
}

export interface FuturesRiskResponse {
  as_of: string;
  kill_switch_active: boolean;
  checks: RiskCheck[];
  account: Record<string, number | string>;
  open_symbols: string[];
  limits: Record<string, number>;
}

export interface DirectionalPredictionRow {
  asset: string;
  p_long: number;
  p_short: number;
  p_neutral: number;
  direction: string;
  confidence: number;
  feature_timestamp: string;
  predicted_at: string;
}

export interface DirectionalModelInfo {
  version: string;
  dataset_version: string;
  horizon_candles: number;
  barrier_pct: number;
  train_rows: number;
  test_rows: number;
  metrics: Record<string, unknown>;
  created_at: string;
}

export interface DirectionalResponse {
  as_of: string;
  model: DirectionalModelInfo | null;
  count: number;
  rows: DirectionalPredictionRow[];
}

export interface BotPosition {
  id: number;
  bracket_id: string;
  entry_mode: string;
  exit_mode: string;
  symbol: string;
  side: string;
  quantity: number;
  entry_price: number;
  mark_price: number;
  margin: number;
  leverage: number;
  stop_price: number;
  take_profit_price: number;
  liquidation_price: number;
  unrealized_pnl: number;
  entry_time: string;
  time_stop_at: string;
  confidence: number;
  funding_paid: number;
  reason: string;
}

export interface BotDecision {
  symbol: string;
  action: string;
  confidence: number;
  reason: string;
  created_at: string;
}

export interface BotSummary {
  key: string;
  name: string;
  strategy: string;
  model_version: string | null;
  enabled: boolean;
  timeframe: string;
  plan: {
    entry: string;
    stop: string;
    take_profit: string;
    max_hold: string;
    scan: string;
    risk_pct: number;
    leverage: number;
    ev_gate: string;
    execution: string;
  };
  last_scan_at: string | null;
  last_signal_count: number;
  best_technical: { symbol: string; score: number; required: number; entry_threshold: number } | null;
  required_probability_long: number;
  starting_balance: number;
  equity: number;
  cash: number;
  available_margin: number;
  margin_used: number;
  unrealized_pnl: number;
  realized_pnl: number;
  fees_paid: number;
  funding_paid: number;
  net_profit: number;
  return_pct: number;
  max_drawdown_pct: number;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  profit_factor: number | null;
  average_win: number;
  average_loss: number;
  today_pnl: number;
  today_trades: number;
  average_fee: number;
  break_even_win_rate: number;
  ev_accepted: number;
  ev_rejected: number;
  maker_fill_rate: number;
  maker_tp_rate: number;
  open_positions: BotPosition[];
  decisions: BotDecision[];
  equity_curve: Array<{ time: string; equity: number; drawdown: number }>;
}

export interface BotsResponse {
  as_of: string;
  count: number;
  bots: BotSummary[];
}

export interface BotToggleResponse {
  ok: boolean;
  message: string;
  bot: { key: string; name: string; enabled: boolean };
}

export interface BotBacktestBot {
  key: string;
  name: string;
  color: string;
  starting_balance: number;
  equity: number;
  net_profit: number;
  return_pct: number;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  profit_factor: number | null;
  average_win: number;
  average_loss: number;
  max_drawdown_pct: number;
  fees_paid: number;
  funding_paid: number;
  long_trades: number;
  short_trades: number;
  long_pnl: number;
  short_pnl: number;
  open_positions: number;
  open_unrealized: number;
  equity_curve: Array<{ time: string; equity: number }>;
}

export interface BotBacktestResponse {
  available: boolean;
  as_of?: string;
  model_version?: string;
  holdout_start?: string;
  holdout_end?: string;
  bars?: number;
  assets?: number;
  news_events?: number;
  ai_events?: number;
  starting_balance?: number;
  risk_per_trade_pct?: number;
  leverage?: number;
  time_stop_minutes?: number;
  bots?: BotBacktestBot[];
  live_only?: string[];
  disclaimer?: string;
}

export interface BotSignal {
  symbol: string;
  base: string;
  side: string;
  score: number;
  confidence: number;
  price: number;
  margin: number;
  leverage: number;
  notional: number;
  stop_price: number;
  take_profit_price: number;
  stop_distance_pct: number;
  technical_score: number;
  news_score: number;
  ai_news_score: number;
  onchain_score: number;
  derivatives_score: number;
  macro_score: number;
  breadth_score: number;
  reasons: string[];
}

export interface BotSignalsResponse {
  bot: string;
  name: string;
  count: number;
  signals: BotSignal[];
}

export interface BotConfigResponse {
  ok: boolean;
  message: string;
  bot: { key: string; name: string; timeframe: string; enabled: boolean };
}

export interface StreamingStatus {
  enabled: boolean;
  running: boolean;
  connected: boolean;
  connected_since?: string | null;
  last_message_at?: string | null;
  last_error?: string | null;
  messages: number;
  snapshots: number;
  symbols: string[];
  streams: string[];
  stale_symbols: string[];
  latency_ms: { p50: number | null; p95: number | null; p99: number | null; samples: number };
  recorder: { rows: number; buffered: number; files: number; bytes: number; root: string } | null;
  message?: string;
}

export interface BotTrade {
  account_key: string;
  account_name: string;
  bracket_id: string;
  entry_mode: string;
  exit_mode: string;
  symbol: string;
  side: string;
  entry_time: string | null;
  exit_time: string | null;
  entry_price: number;
  exit_price: number | null;
  quantity: number;
  notional: number;
  margin: number;
  leverage: number;
  stop_price: number;
  take_profit_price: number;
  pnl: number;
  return_pct: number;
  fees: number;
  funding: number;
  exit_reason: string;
  confidence: number;
  ev_net_edge_pct: number;
  ev_cost_pct: number;
  ev_tp_cost_multiple: number;
  ev_reason: string;
  reason: string;
}

export interface BotTradesResponse {
  as_of: string;
  count: number;
  trades: BotTrade[];
}
