# NEXUS Crypto AI — Data Model

**Operational database:** SQLite (`data/database/nexus.sqlite`), WAL mode  
**Analytical store:** Parquet under `data/parquet/`  
**Model artifacts:** `artifacts/models/`  
**Source of schema:** `src/nexus/storage/models.py`

---

## 1. Storage overview

```text
data/
  database/nexus.sqlite          operational state, all engines, AI logs
  parquet/candles/<SYMBOL>/      long-term OHLCV history by timeframe
  parquet/features/<SYMBOL>/     computed feature history
  raw/                           provider snapshots and caches
  bot_backtest.json              latest Bot Lab holdout replay
  observation_start.json         Phase 15 marker
  STOP_TRADING                   optional kill-switch file
  parquet/streams/1s/            websocket 1s snapshots by symbol/date

artifacts/
  models/*.joblib                trained model binaries
  models/*-holdout.parquet       out-of-sample rows + probabilities

logs/
  nexus.log                      rotating app log
  api.out / api.err              process stdout/stderr
```

SQLite is the source of truth for live state. Parquet is the long-term analytical store and is used for training/replay. The API and engines read recent windows from SQLite.

---

## 2. Entity groups

### 2.1 Universe and market data

#### `assets`

One row per active tradable asset.

| Column | Type | Notes |
|---|---|---|
| `symbol` | string | e.g. `BTC/USDT` |
| `base`, `quote` | string | e.g. `BTC`, `USDT` |
| `exchange` | string | Binance |
| `binance_symbol` | string | e.g. `BTCUSDT` |
| `rank` | int | Universe rank |
| `liquidity_status` | string | Active/limited/etc. |
| `last_seen` | datetime | Last universe refresh |
| `is_active` | bool | Soft-delete flag |

#### `candles`

Operational OHLCV window.

| Column | Type | Notes |
|---|---|---|
| `symbol`, `timeframe` | string | Composite lookup |
| `open_time`, `close_time` | datetime | UTC |
| `open`, `high`, `low`, `close` | float | Price |
| `volume`, `quote_volume` | float | Base/quote volume |
| `trades` | int | Trade count |
| `source` | string | `binance` |
| `exchange` | string | `binance` |

Index: `(symbol, timeframe, open_time)`.

#### `market_snapshots`

Latest ticker snapshot per asset.

| Column | Notes |
|---|---|
| `symbol` | Asset |
| `bid`, `ask`, `spread_bps` | Top-of-book |
| `last_price`, `quote_volume`, `change_24h_pct` | Ticker |
| `observed_at` | UTC timestamp |

Used by spot/futures queries and trading sizing.

---

### 2.2 News and AI

#### `news_events`

| Column | Notes |
|---|---|
| `event_id` | Primary key, stable hash |
| `source`, `source_tier`, `url`, `canonical_url` | Provenance |
| `title`, `summary` | Content |
| `published_at`, `collected_at` | UTC |
| `text_hash` | Dedupe key |
| `cluster_id` | Similar-headline cluster |
| `category`, `credibility`, `direction`, `impact_horizon`, `confidence` | Rules classification |
| `is_high_impact` | High-impact flag |
| `analysis_status` | `rules` / `ai` / etc. |
| `analysis_json` | Validated AI interpretation |
| `translation_json` | English translation cache |
| `model`, `prompt_version` | AI provenance |

#### `news_event_assets`

Many-to-many mapping between an event and affected assets.

| Column | Notes |
|---|---|
| `event_id` | FK to `news_events.event_id` (cascade) |
| `asset` | Base asset, e.g. `BTC` |
| `relevance` | 0–1 mapping strength |

Unique: `(event_id, asset)`.

#### `news_clusters`

| Column | Notes |
|---|---|
| `cluster_id` | Primary key |
| `representative_event_id` | Lead event |
| `member_count` | Cluster size |
| `first_seen`, `last_seen` | UTC |

#### `ai_call_log`

| Column | Notes |
|---|---|
| `provider`, `model` | Provider/model used |
| `event_id` | Related news event |
| `status` | `ok`, `error`, etc. |
| `prompt_version` | Prompt identifier |
| `latency_ms`, `total_tokens` | Usage |
| `error` | Truncated error |
| `created_at` | UTC |

Used for daily AI budget (`max_event_calls`) and provenance.

---

### 2.3 Derivatives, on-chain, macro

#### `derivatives_metrics`

| Column | Notes |
|---|---|
| `exchange`, `symbol` | Provider/symbol |
| `funding_rate` | Current funding |
| `mark_price` | Mark |
| `open_interest` | OI |
| `long_short_ratio` | Positioning |
| `taker_buy_sell_ratio` | Taker flow |
| `observed_at` | UTC |

Index: `(symbol, observed_at)`.

#### `onchain_metrics`

| Column | Notes |
|---|---|
| `chain`, `asset` | e.g. `bitcoin`/`BTC` |
| `metric` | `hash_rate`, `transactions`, etc. |
| `value`, `unit` | Observation |
| `provider` | blockchain.info / RPC |
| `observed_at` | UTC |

Coverage is BTC/ETH only.

#### `macro_observations`

| Column | Notes |
|---|---|
| `series_id` | `dxy`, `spx`, `us10y` |
| `name`, `value`, `unit` | Series |
| `change_1d_pct` | Daily change |
| `provider` | Yahoo |
| `observed_at` | UTC |

---

### 2.4 Models and predictions

#### `model_runs` (legacy binary)

| Column | Notes |
|---|---|
| `model_version` | Unique |
| `dataset_version` | Dataset identity |
| `model_type` | XGBoost |
| `horizon_candles`, `threshold` | Training config |
| `train_rows`, `test_rows` | Counts |
| `metrics_json` | Holdout/walk-forward metrics |
| `calibration_json` | Calibration bins |
| `feature_list_json` | Feature names |
| `artifact_path` | Joblib path |
| `created_at` | UTC |

#### `predictions` (legacy binary)

| Column | Notes |
|---|---|
| `model_version`, `asset` | Identity |
| `probability` | P(long) |
| `side` | long/short/neutral |
| `confidence` | Model confidence |
| `feature_timestamp`, `predicted_at` | UTC |

#### `directional_model_runs`

| Column | Notes |
|---|---|
| `model_version` | Unique |
| `dataset_version` | Dataset identity |
| `horizon_candles` | Default 15 |
| `barrier_pct` | Minimum barrier |
| `train_rows`, `test_rows` | Counts |
| `metrics_json` | Accuracy/log loss/precision/recall/holdout path |
| `calibration_json` | Reserved |
| `feature_list_json` | 30 features |
| `artifact_path` | Joblib path |
| `created_at` | UTC |

#### `directional_predictions`

| Column | Notes |
|---|---|
| `model_version`, `asset` | Identity |
| `p_long`, `p_short`, `p_neutral` | Class probabilities |
| `direction` | argmax with 0.40 floor |
| `confidence` | Max probability |
| `feature_timestamp`, `predicted_at` | UTC |

Indexes: `(asset, predicted_at)`, `(model_version)`.

---

### 2.5 Spot paper ledger

#### `paper_account`

| Column | Notes |
|---|---|
| `starting_balance`, `cash` | USDT |
| `realized_pnl`, `fees_paid` | Performance |
| `created_at`, `updated_at` | UTC |

Single row in practice.

#### `paper_orders`

| Column | Notes |
|---|---|
| `symbol`, `side` | Long-only spot |
| `stake_amount` | Requested stake |
| `status` | pending/filled/rejected |
| `requested_price`, `fill_price` | Prices |
| `fee`, `rejection_reason` | Execution detail |
| `created_at`, `approved_at` | UTC |

#### `paper_fills`

Execution records linked to orders/positions.

#### `paper_positions`

| Column | Notes |
|---|---|
| `symbol`, `side` | Long-only |
| `quantity`, `entry_price` | Position |
| `stake_amount`, `stop_price` | Risk |
| `status` | open/closed |
| `exit_price`, `exit_time` | Close |
| `realized_pnl`, `fees_paid` | P&L |

#### `portfolio_snapshots`

Equity/cash/exposure/drawdown time series for the spot account.

---

### 2.6 Manual futures ledger

#### `futures_account`

| Column | Notes |
|---|---|
| `starting_balance`, `cash` | USDT |
| `realized_pnl`, `fees_paid`, `funding_paid` | Performance |
| `day_date`, `day_start_equity` | Daily loss gate |
| `created_at`, `updated_at` | UTC |

#### `futures_orders`

| Column | Notes |
|---|---|
| `symbol`, `side` | Long/short |
| `margin`, `leverage`, `notional`, `quantity` | Sizing |
| `stop_price`, `take_profit_price` | Protective levels |
| `status` | pending/filled/rejected |
| `requested_price`, `fill_price`, `fee` | Execution |
| `rejection_reason`, `origin` | Audit |
| `created_at`, `approved_at` | UTC |

#### `futures_fills`

Entry/exit fill records with price, quantity, fee, and reason.

#### `futures_positions`

| Column | Notes |
|---|---|
| `symbol`, `side` | Long/short |
| `quantity`, `entry_price`, `notional`, `margin`, `leverage` | Position |
| `stop_price`, `take_profit_price`, `liquidation_price` | Risk |
| `time_stop_at` | Optional max hold |
| `status` | open/closed |
| `exit_price`, `exit_time` | Close |
| `realized_pnl`, `fees_paid`, `funding_paid` | P&L |

#### `futures_portfolio_snapshots`

Equity, cash, margin used, unrealized/realized P&L, open positions, drawdown.

---

### 2.7 Bot Lab ledger

#### `bot_accounts`

| Column | Notes |
|---|---|
| `key` | `momentum`, `sentiment`, `ensemble` |
| `name` | Display name |
| `strategy` | Normalized strategy key |
| `timeframe` | `1s`/`1m`/`5m`/`15m`/`30m`/`1h` |
| `model_version` | Used by Ensemble |
| `starting_balance`, `cash` | USDT |
| `realized_pnl`, `fees_paid`, `funding_paid` | Performance |
| `day_date`, `day_start_equity` | Daily loss gate |
| `last_entry_minute` | Entry throttle key |
| `last_ev_log_minute` | 1s EV rejection log throttle |
| `last_scan_at`, `last_signal_count` | Diagnostics |
| `enabled` | Start/stop state |
| `created_at`, `updated_at` | UTC |

#### `bot_positions`

| Column | Notes |
|---|---|
| `account_id`, `symbol`, `side` | Identity |
| `bracket_id` | Bracket identifier from the manager |
| `entry_mode`, `exit_mode` | Maker / taker / fallback execution |
| `quantity`, `entry_price`, `entry_time` | Entry |
| `notional`, `margin`, `leverage` | Sizing |
| `stop_price`, `take_profit_price`, `liquidation_price` | Risk |
| `time_stop_at` | Max hold |
| `status` | open/closed |
| `exit_price`, `exit_time`, `last_funding_at` | Close/funding |
| `realized_pnl`, `fees_paid`, `funding_paid` | P&L |
| `entry_confidence`, `reason` | Explainability |

Index: `(account_id, status)`.

#### `bot_snapshots`

Equity curve points: cash, equity, margin used, realized/unrealized P&L, open positions.

#### `bot_decisions`

| Column | Notes |
|---|---|
| `account_id`, `symbol` | Identity |
| `action` | `open_long`, `open_short`, `close_stop`, etc. |
| `confidence` | Signal confidence |
| `reason` | Human-readable reason |
| `sources_json` | Technical/news/AI/derivatives/macro/breadth/model/order-book/on-chain scores |
| `created_at` | UTC |

Index: `(account_id, created_at)`.

#### `ev_decisions`

Audit log for the fee-aware expected-value gate.

| Column | Notes |
|---|---|
| `account_id`, `symbol`, `timeframe`, `strategy`, `side` | Candidate identity |
| `p_win` | Probability used for the target-before-stop estimate |
| `tp_pct`, `stop_pct`, `hold_minutes` | Bracket assumptions |
| `expected_gross_pct` | `p_win × TP − (1−p_win) × stop` |
| `cost_pct` | Fees + two-sided slippage + expected funding |
| `net_edge_pct` | Expected gross minus cost |
| `min_required_edge_pct` | Configurable edge threshold |
| `tp_cost_multiple` | TP divided by round-trip cost |
| `accepted` | Gate decision |
| `reason` | Human-readable rejection/acceptance reason |
| `bracket_preset` | `scalp_05`, `scalp_03`, or `volatility_scaled` |
| `created_at` | UTC |

Index: `(account_id, created_at)`.

**1s rejection logging** is throttled to one row per account per minute to avoid 86k rows/day; accepted 1s trades and all candle-bot candidates are logged individually.

---

### 2.8 System events

#### `system_events`

| Column | Notes |
|---|---|
| `component` | e.g. `market_data`, `paper_execution`, `ai` |
| `severity` | info/warning/error |
| `event_type` | e.g. `data_quality`, `observation_restarted` |
| `message` | Human-readable |
| `correlation_id` | Optional trace |
| `timestamp` | UTC |

Used by `/api/system/events` and the health page.

---

## 3. Logical relationships

```mermaid
erDiagram
    ASSETS ||--o{ CANDLES : "has"
    ASSETS ||--o{ MARKET_SNAPSHOTS : "has"
    NEWS_EVENTS ||--o{ NEWS_EVENT_ASSETS : "maps"
    ASSETS ||--o{ NEWS_EVENT_ASSETS : "affected by"
    NEWS_EVENTS ||--o{ AI_CALL_LOG : "analyzed by"

    MODEL_RUNS ||--o{ PREDICTIONS : "produces"
    DIRECTIONAL_MODEL_RUNS ||--o{ DIRECTIONAL_PREDICTIONS : "produces"

    PAPER_ACCOUNT ||--o{ PAPER_ORDERS : "owns"
    PAPER_ORDERS ||--o{ PAPER_FILLS : "fills"
    PAPER_ACCOUNT ||--o{ PAPER_POSITIONS : "owns"
    PAPER_ACCOUNT ||--o{ PORTFOLIO_SNAPSHOTS : "snapshots"

    FUTURES_ACCOUNT ||--o{ FUTURES_ORDERS : "owns"
    FUTURES_ORDERS ||--o{ FUTURES_FILLS : "fills"
    FUTURES_ACCOUNT ||--o{ FUTURES_POSITIONS : "owns"
    FUTURES_ACCOUNT ||--o{ FUTURES_PORTFOLIO_SNAPSHOTS : "snapshots"

    BOT_ACCOUNTS ||--o{ BOT_POSITIONS : "owns"
    BOT_ACCOUNTS ||--o{ BOT_SNAPSHOTS : "snapshots"
    BOT_ACCOUNTS ||--o{ BOT_DECISIONS : "logs"
    BOT_ACCOUNTS ||--o{ EV_DECISIONS : "gates"
```

Most relationships are logical IDs rather than enforced foreign keys, except the news mapping and several cascade rules. The application validates ownership and status before mutating.

---

## 4. Parquet layout

```text
data/parquet/candles/<SYMBOL>/<timeframe>.parquet
data/parquet/features/<SYMBOL>/<timeframe>.parquet
data/parquet/streams/1s/<SYMBOL>/<YYYY-MM-DD>/<HHMMSS>-<id>.parquet
```

Candle columns match the `Candle` model: open/close time, OHLC, volume, quote volume, trades, source.

Feature Parquet files include the technical indicators and regimes from `compute_features`.

Stream snapshot columns:

```text
timestamp, symbol, mark_price, index_price, funding_rate,
bid, ask, bid_qty, ask_qty, spread_bps,
depth_bid_5, depth_ask_5, depth_imbalance,
buy_volume, sell_volume, trade_count, vwap,
latency_ms, stale
```

The recorder writes zstd-compressed files, retains `streaming.retention_days`, and enforces `streaming.max_disk_gb`.

### File-write pattern

1. Write to `<name>.parquet.tmp`.
2. Atomically replace `<name>.parquet`.
3. Upsert the operational SQLite window.

This avoids readers seeing a partially written file.

---

## 5. Model artifacts

### Legacy binary

```text
artifacts/models/xgb-<timestamp>.joblib
```

Contains the model, feature list, version, horizon, calibration, and metadata.

### 3-class directional

```text
artifacts/models/dir-<timestamp>.joblib
artifacts/models/dir-<timestamp>-holdout.parquet
```

The holdout Parquet contains:

- `open_time`, `asset`, `symbol`
- OHLCV
- `atr_pct`, `technical_score`, `trend_regime`
- `direction_label` (0/1/2)
- `p_short`, `p_neutral`, `p_long`

It is used by the Bot Lab holdout replay and is referenced from the model run's `metrics_json.holdout_path`.

### Bot replay

`data/bot_backtest.json` contains:

- model version and holdout date range
- bars/assets/news counts
- per-bot net profit, win rate, profit factor, drawdown, fees, funding
- long/short breakdown
- 500-point equity curves
- last 200 trades per bot
- disclaimer and live-only overlay notes

---

## 6. Data lifecycle and retention

- Candles: Parquet is long-term; SQLite holds a recent operational window and may be rebuilt from Parquet.
- Snapshots/derivatives/on-chain/macro: append-only with timestamp indexes.
- News: deduped by hash/canonical URL; clusters retained.
- AI logs: retained for budget/provenance; daily budget counts calls since UTC midnight.
- Paper/futures/bot ledgers: retained indefinitely for audit.
- System events: append-only; no automatic pruning in the current release.
- `storage.retention_days` is configured (400 days) but full automated pruning of every table is not implemented in the current release.

---

## 7. Data quality rules

- OHLC consistency and positive prices.
- Duplicate candle timestamps removed.
- Missing candles/gaps recorded as warnings.
- Stale candles flagged in health checks.
- News dedupe by hash and canonical URL.
- AI JSON must satisfy the expected schema before persistence.
- Provider payloads are parsed defensively and failed requests are logged, not silently swallowed.

---

## 8. Backup and recovery

Minimum backup set:

```text
data/database/nexus.sqlite
data/parquet/
data/bot_backtest.json
data/observation_start.json
artifacts/models/
config/settings.yaml
```

Before copying SQLite, checkpoint WAL:

```sql
PRAGMA wal_checkpoint(TRUNCATE);
```

Restore by stopping the API, replacing the files, and restarting. See [OPERATIONS.md](OPERATIONS.md).

---

*End of data-model document.*
