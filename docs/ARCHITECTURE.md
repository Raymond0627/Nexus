# NEXUS Crypto AI — System Architecture

**Status:** local-first research and paper-trading platform  
**Mode:** paper only; live order placement is disabled  
**Backend:** Python 3.12 · FastAPI · SQLAlchemy · SQLite (WAL) · pandas · XGBoost  
**Frontend:** React 18 · Vite · TypeScript · Recharts · lightweight-charts  
**Current release:** Phase E — microstructure features + maker-first paper fills (see `git log -1`)

---

## 1. Purpose and scope

NEXUS Crypto AI is a local-first crypto market-intelligence and paper-trading system. It collects free public market data, builds technical and contextual features, trains prediction models, produces long/short/neutral signals, and executes those signals only against simulated paper accounts.

The system deliberately does **not**:

- place live orders,
- store exchange trading keys,
- enable spot or futures leverage outside the paper simulator,
- use paid data or paid AI providers when a free alternative is available,
- compress the mandatory seven-day Phase 15 observation gate.

The three execution surfaces are independent:

1. **Spot paper account** — long-only spot simulation.
2. **Manual perpetual-futures paper account** — user-reviewed long/short orders with leverage, stops, take-profit, funding, and liquidation.
3. **Bot Lab accounts** — three autonomous paper-futures accounts, each with its own starting balance and strategy configuration.

---

## 2. Design principles

| Principle | Implementation |
|---|---|
| Local-first | API binds to loopback; SQLite and Parquet live under the project; React runs locally. |
| Paper-only safety | `assert_paper_mode()` refuses to start if live trading or spot leverage is enabled. |
| Free data only | Binance public REST, CoinGecko public list, free RSS, Yahoo public chart endpoints, public on-chain endpoints. |
| Deterministic execution | Rules, calibrated probabilities, risk gates, and explicit stop/TP logic control orders. The LLM interprets news; it never places orders. |
| Auditability | Every paper order, fill, position, bot decision, AI call, and system event is persisted. |
| Fail-safe | Kill switch, daily-loss gate, margin/notional caps, stale-data checks, and loopback-only binding. |
| Explainability | Bot cards expose entry rule, stop, take-profit, maximum hold, risk, leverage, scan cadence, and the best current candidate. |

---

## 3. System context

```mermaid
flowchart LR
    U[User / operator] --> UI[React dashboard]
    UI -->|JSON over loopback| API[FastAPI application]

    API --> DB[(SQLite WAL)]
    API --> PQ[(Parquet candle store)]
    API --> AR[(Model + backtest artifacts)]
    API --> LOG[(Logs / system events)]

    SCH[APScheduler background jobs] --> API
    SCH --> DB
    SCH --> PQ

    FEED[Binance mark-price feed<br/>1-second refresh] --> API
    FEED --> SCH

    API --> P1[Binance public REST]
    API --> P2[CoinGecko public API]
    API --> P3[Free RSS publishers]
    API --> P4[Yahoo Finance public charts]
    API --> P5[Blockchain.info / public Ethereum RPC]
    API --> AI[OpenCode Go / DeepSeek<br/>optional, budgeted]
    API --> OBS[Obsidian Local REST API<br/>optional]
```

### Trust boundaries

- The **dashboard** is a local UI; it has no exchange credentials.
- The **API** is the only process that talks to providers and paper engines.
- **AI providers** receive only news text and prompt-scoped context. They cannot call the paper engine or risk engine.
- **External market data** is untrusted and validated before storage.
- **Obsidian** is an optional outbound note sink; it is never a source of trading decisions.

---

## 4. Runtime topology

```mermaid
flowchart TB
    subgraph Browser["Browser / local desktop"]
        REACT[React SPA<br/>Vite dev or preview :5173]
    end

    subgraph Backend["Python process"]
        UV[Uvicorn / FastAPI :8000]
        CACHE[Market cache warmer thread]
        MARKS[FuturesMarkFeed thread<br/>1s premiumIndex poll]
        SCHED[APScheduler<br/>UTC background jobs]
        BOT[Bot engine]
        PAPER[Spot paper engine]
        FUT[Manual futures engine]
        AIROUTER[AI router]
    end

    subgraph Storage["Local storage"]
        SQLITE[(data/database/nexus.sqlite)]
        PARQUET[(data/parquet)]
        ART[(artifacts)]
        LOGS[(logs)]
    end

    REACT -->|/api proxy| UV
    UV --> PAPER
    UV --> FUT
    UV --> BOT
    UV --> AIROUTER
    UV --> SQLITE
    UV --> PARQUET
    CACHE --> SQLITE
    MARKS --> UV
    SCHED --> BOT
    SCHED --> FUT
    SCHED --> PAPER
    SCHED --> SQLITE
    SCHED --> PARQUET
    BOT --> SQLITE
    FUT --> SQLITE
    PAPER --> SQLITE
    AIROUTER --> SQLITE
    ART --> UV
    LOGS --> UV
```

### Process model

- **Uvicorn process** owns the FastAPI app, the scheduler, the mark-price feed thread, and a market-cache warmer thread.
- The **scheduler** is a `BackgroundScheduler` in UTC. It runs ingestion, snapshots, stops, bot cycles, and candle refreshes.
- The **mark feed** polls Binance USD-M `premiumIndex` every second and keeps a bounded in-memory history per symbol (300 points).
- The **cache warmer** recomputes the 44-asset market scan every 60 seconds so dashboard tabs do not all pay the first calculation cost.
- SQLite uses WAL mode, a 15-second busy timeout, foreign keys, and `synchronous=NORMAL`.

---

## 5. Backend module map

| Package | Responsibility |
|---|---|
| `nexus.api` | FastAPI app factory, routes, response schemas, query/caching helpers. |
| `nexus.core` | Typed settings, logging, paper-mode safety, observation gate, scheduler. |
| `nexus.adapters` | Thin provider clients: Binance spot/futures, CoinGecko, RSS, Yahoo, Blockchain.info, Ethereum RPC, mark feed. |
| `nexus.ingestion` | Universe construction, candle download/validation/upsert, news cycle, derivatives, on-chain, macro. |
| `nexus.intelligence` | Technical indicators/features/regimes, news scoring, spot signals, futures signals. |
| `nexus.quant` | Dataset construction, triple-barrier labels, legacy model training, 3-class directional model, backtest/event study. |
| `nexus.execution` | Spot paper engine, manual futures paper engine, Bot Lab engine, bot holdout backtest. |
| `nexus.storage` | SQLAlchemy models, database/session wrapper, repositories. |
| `nexus.ai` | Provider clients, prompt templates, AI router/budget, news translation/analysis, Obsidian memory. |
| `nexus.reporting` | Daily Markdown report and event-note rendering. |
| `nexus.cli` | Operational CLI for data, models, signals, risk, AI, Obsidian, and bots. |
| `frontend` | React dashboard with route-level lazy loading and polling-based live data. |

---

## 6. Data acquisition

### 6.1 Sources and cadence

| Source | Adapter | Data | Cadence / trigger | Storage |
|---|---|---|---|---|
| Binance Spot REST | `adapters/exchanges/binance.py` | USDT pairs, tickers, 24h volume, klines | Universe refresh + explicit CLI download + 30s futures candle refresh | SQLite + Parquet |
| Binance USD-M Futures | `adapters/derivatives/binance_futures.py` | Funding, mark price, open interest, long/short ratio, taker ratio | Every 15 min via scheduler; explicit CLI | SQLite |
| Binance premiumIndex | `adapters/derivatives/marks.py` | 1-second mark/index/funding snapshots | 1s background thread | In-memory only; 1s chart seeds from spot 1s klines and merges live marks |
| Binance USD-M websocket | `streaming/service.py` | `bookTicker`, `depth5@100ms`; `markPrice@1s`/`aggTrade` when available | Continuous, reconnect/backoff | 1s snapshots to Parquet |
| Binance spot websocket | `streaming/service.py` | `aggTrade` trade-flow proxy | Continuous, reconnect/backoff | 1s snapshots to Parquet |
| CoinGecko | `adapters/market/coingecko.py` | Coin list and crypto-native filtering | Universe refresh | SQLite + raw cache |
| Free RSS | `adapters/news/rss.py` | Headlines, summaries, links | Every 15 min | SQLite |
| Yahoo Finance | `adapters/macro/yahoo_finance.py` | DXY, S&P 500, US 10Y proxies | Every 60 min | SQLite |
| Blockchain.info | `adapters/onchain/blockchain_info.py` | BTC hash rate, transactions, volume, mempool | Every 30 min | SQLite |
| Public Ethereum RPC | `adapters/onchain/ethereum_rpc.py` | ETH block/gas/transaction metrics | Every 30 min | SQLite |

> The 1s chart is **synthetic**: Binance spot 1s klines seed the view, then live mark ticks update it. It is not a native futures 1s candle feed.

### 6.2 Candle pipeline

```mermaid
flowchart LR
    B[Binance klines] --> V[validate_candles]
    V --> C[clean + dedupe]
    C --> P[Parquet per symbol/timeframe]
    C --> R[SQLite upsert]
    P --> Q[Load window for features]
    R --> Q
    Q --> F[compute_features]
```

- Historical downloads are explicit CLI operations (`download`, `futures-data`), not silent scheduler downloads.
- `refresh_recent_candles` fetches only the newest few candles per symbol and upserts them without replacing full history.
- Candle quality checks record gaps, duplicates, stale timestamps, and invalid OHLC values as `system_events`.
- The bot engine refreshes 5m/15m/30m/1h candles for active bot timeframes every 120 seconds.

### 6.3 News pipeline

```mermaid
flowchart LR
    RSS[Free RSS feeds] --> D[dedupe by hash/canonical URL]
    D --> C[cluster similar headlines]
    C --> T[classify category + impact]
    T --> M[map assets and relevance]
    M --> S[rule-based direction + credibility]
    S --> DB[(news_events + news_event_assets)]
    DB --> AI[optional AI analysis]
    AI --> DB
    DB --> UI[Newsroom / signals]
```

Rules first, AI second. AI is optional, budgeted, and only applied to selected high-impact events unless explicitly requested per event.

### 6.4 Universe construction

- Pulls Binance USDT spot pairs and CoinGecko metadata.
- Filters stablecoins, leveraged tokens, tokenized stocks, low-volume pairs, and excessive spreads.
- Target count: 50 assets; current active universe: 44.
- Stores `assets` rows with rank, liquidity status, and provider metadata.

---

### 6.5 Streaming ingest and market recorder

Phase C adds a continuous, thread-backed websocket service:

- **Futures connection** (`wss://fstream.binance.com/stream`): `bookTicker`, `depth5@100ms`, plus `markPrice@1s`/`aggTrade` when the venue delivers them.
- **Spot trade-flow connection** (`wss://stream.binance.com:9443/stream`): `aggTrade` as a liquid trade-flow proxy.
- The service maintains per-symbol live state, detects stale symbols, reconnects with exponential backoff, and records one aggregated row per symbol per second to Parquet.
- Mark/index/funding fall back to the REST mark feed, so the recorder still has a mark price even when the futures mark stream is unavailable in the local environment.
- The recorder writes `data/parquet/streams/1s/<SYMBOL>/<DATE>/<HHMMSS>-<id>.parquet` with zstd compression, then prunes by retention days and disk cap.
- Health is exposed at `/api/streaming/status`: connection flags, message/snapshot counts, stale symbols, latency p50/p95/p99, and recorder row/file/byte counts.

This is the data foundation for order-book and trade-flow features and for deterministic replay.

## 7. Storage layer

### 7.1 SQLite (operational state)

SQLite is the source of truth for live system state:

- universe and market snapshots,
- candles (operational window; Parquet is the long-term store),
- news and AI logs,
- derivatives/on-chain/macro observations,
- model runs and predictions,
- spot paper ledger,
- manual futures ledger,
- bot accounts, positions, snapshots, and decisions,
- system events.

See [DATA_MODEL.md](DATA_MODEL.md) for the full entity catalog.

### 7.2 Parquet (analytical history)

```text
data/parquet/
  candles/<SYMBOL>/<timeframe>.parquet
  features/<SYMBOL>/<timeframe>.parquet
```

- One file per symbol/timeframe; atomic replacement via `.tmp` then rename.
- Used for historical training, backtests, and reproducible data snapshots.
- SQLite remains the query surface for the API and engines.

### 7.3 Artifacts

```text
artifacts/models/
  <version>.joblib                 # legacy binary model
  dir-<timestamp>.joblib           # 3-class directional model
  dir-<timestamp>-holdout.parquet  # out-of-sample rows + probabilities
data/bot_backtest.json             # latest Bot Lab holdout replay
```

### 7.4 Raw and logs

```text
data/raw/                          # timestamped provider snapshots / caches
logs/nexus.log                     # rotating app log
logs/api.out / logs/api.err        # local process stdout/stderr
data/observation_start.json        # Phase 15 marker
data/STOP_TRADING                  # optional kill-switch file
```

---

## 8. Intelligence layer

### 8.1 Technical features

The technical engine computes, per asset and timeframe:

- EMA 20/50/200, RSI 14, MACD signal/histogram, Bollinger width, ATR%, ADX/DI, OBV slope, VWAP, volume z-score.
- Trend regime: `bull`, `bear`, `sideways`, `unknown`.
- Volatility regime: `low`, `normal`, `high`, `extreme`.
- A bounded technical score in `[-1, +1]` combining trend, RSI, MACD, and ADX.

Feature windows are loaded from SQLite (and/or Parquet) with enough warm-up candles for EMA200 and other long-window indicators.

### 8.2 News scoring

Two parallel news streams are exposed to signals:

1. **Rules score** — direction × credibility × asset relevance, decayed over a 3-day window.
2. **AI score** — only events with `analysis_status=ai`; uses AI direction and confidence, weighted by credibility and relevance.

The Newsroom can request translation and AI interpretation on demand. The AI output is validated against a JSON schema before persistence.

### 8.3 Derivatives score

Contrarian positioning score:

```text
funding_component   = clamp(-funding_rate / 0.0005)
positioning_component = clamp(-(long_short_ratio - 1) * 1.5)
score = clamp((funding_component + positioning_component) / 2)
```

Crowded longs are treated as a warning, not a buy signal.

### 8.4 On-chain, macro, breadth

- **On-chain:** BTC/ETH activity metrics; used as a live-only veto/context for bots (coverage is explicitly limited).
- **Macro:** DXY and S&P 500 daily-change regime (`risk-on`, `risk-off`, `mixed`, `unknown`).
- **Breadth:** cross-sectional bull/bear trend balance across the 44-asset universe.

### 8.5 Prediction models

#### Legacy binary baseline

- Triple-barrier labels, long-only upper barrier vs lower/timeout.
- XGBoost classifier with walk-forward validation, calibration, holdout metrics, and event study.
- Exposed through `/api/intelligence/predictions`; retained for research comparison.

#### Symmetric 3-class directional model

- Labels:
  - `0` = short barrier hit first
  - `1` = neutral / neither barrier
  - `2` = long barrier hit first
- Symmetric ATR-scaled barriers with a minimum cost-aware barrier (default 0.3%).
- 1m features, 15-candle horizon, chronological 75/25 split.
- XGBoost `multi:softprob`, 3 classes.
- Outputs `P(long)`, `P(short)`, `P(neutral)`, direction, confidence.
- Writes the latest predictions to `directional_predictions` and the holdout feature/probability frame to Parquet.
- Current holdout (Nov 23–28, 2026): accuracy ~51.0%, log loss ~0.898. This is a modest research model, not a certainty.

```mermaid
flowchart LR
    C[1m candles] --> F[technical features]
    F --> L[symmetric triple-barrier labels]
    L --> S[chronological 75/25 split]
    S --> X[XGBoost multi:softprob]
    X --> P[P long / P short / P neutral]
    P --> DB[(directional_predictions)]
    X --> H[holdout parquet]
    H --> BT[Bot Lab holdout replay]
```

### 8.6 Signal aggregation

Spot and futures signal engines combine available components with normalized weights. Missing components are dropped and remaining weights are renormalized.

Futures watchlist weights:

```text
technical    0.55
prediction   0.20
news         0.15
derivatives  0.10
```

The futures signal table also exposes the 3-class probabilities and model direction. A composite above the minimum strength produces long/short; otherwise neutral.

---

## 9. Risk engine

Risk gates exist at three levels.

### 9.1 Spot paper risk

- Paper mode only; no leverage.
- Max open positions, risk per trade, max stake %, daily loss limit, total exposure cap, correlation cap.
- Manual approval required by default.
- Kill-switch file blocks new orders.

### 9.2 Manual futures paper risk

- Max 30x leverage; default 3x.
- Max open positions (default 2 for the manual account).
- One position per asset.
- Margin, notional, daily-loss, and kill-switch checks.
- Stop required at 10x or higher.
- Liquidation price from leverage + maintenance margin.
- Funding charged every 8 hours.
- Taker fee and slippage applied on entry/exit.

### 9.3 Bot risk

- No arbitrary position-count cap; margin, notional, and daily-loss caps still apply.
- 0.25% equity risk per trade (0.05% for the 1s tick demo).
- 3x default leverage, 30x maximum.
- 50% maximum total margin; 500% maximum notional.
- 2% daily loss stop; blocks new entries for the rest of the UTC day.
- One position per asset; cooldown after closing.
- Stop required on every position.
- Live-only order-book imbalance veto and BTC/ETH on-chain veto.

---

## 10. Paper execution

### 10.1 Spot paper lifecycle

```mermaid
sequenceDiagram
    participant UI as Dashboard
    participant API as FastAPI
    participant RISK as Spot risk
    participant DB as SQLite
    UI->>API: POST /api/paper/orders
    API->>RISK: validate size, exposure, correlation, kill switch
    RISK-->>API: pass
    API->>DB: PaperOrder(status=pending)
    UI->>API: POST /api/paper/orders/{id}/approve
    API->>DB: PaperFill + PaperPosition
    API->>DB: account/portfolio update
    API-->>UI: PaperActionResponse
```

Stop checks are also run by the scheduler every 5 minutes and by an explicit `/api/paper/check-stops` endpoint.

### 10.2 Manual futures lifecycle

```mermaid
sequenceDiagram
    participant UI as Futures terminal
    participant API as FastAPI
    participant RISK as Futures risk
    participant FEED as Mark feed
    participant DB as SQLite
    UI->>API: POST /api/futures/orders
    API->>RISK: max positions, margin, notional, daily loss, kill switch
    RISK-->>API: pass
    API->>FEED: current mark/funding
    API->>DB: FuturesOrder(status=pending)
    UI->>API: POST /api/futures/orders/{id}/approve
    API->>RISK: re-check at approval time
    API->>DB: FuturesFill + FuturesPosition
    API-->>UI: position
    Note over API,DB: scheduler checks stop/TP/liquidation every 5s
    UI->>API: POST /api/futures/positions/{id}/close
    API->>DB: FuturesFill(close) + realized PnL + funding
```

Futures mechanics:

- Market-style fills at mark ± slippage.
- Taker fee on entry and exit.
- Funding accrued every 8 hours (`rate × notional × periods × side`).
- Liquidation when mark crosses the leverage-derived liquidation price.
- Stop, take-profit, and time-stop exits are checked continuously by the scheduler.
- Orders can be queued (manual approval) or quick-filled.

### 10.3 Account isolation

| Account | Starting balance | Exposure |
|---|---:|---|
| Spot paper | $10,000 | Long-only spot |
| Manual futures paper | $10,000 | Long/short separate ledger |
| Bot: Momentum | $10,000 | Bot ledger |
| Bot: Event & Sentiment | $10,000 | Bot ledger |
| Bot: Ensemble | $10,000 | Bot ledger |

Bot accounts are intentionally independent so that the three-model comparison is not contaminated by manual trades.

---

## 11. Bot Lab architecture

### 11.1 Accounts and lifecycle

```mermaid
flowchart LR
    DEF[BOT_DEFS] --> ENSURE[ensure_bots]
    ENSURE --> A1[Momentum account]
    ENSURE --> A2[Event & Sentiment account]
    ENSURE --> A3[Ensemble account]
    A1 --> STATE[BotAccount state]
    A2 --> STATE
    A3 --> STATE
    STATE --> POS[BotPosition]
    STATE --> DEC[BotDecision]
    STATE --> SNAP[BotSnapshot]
```

- Accounts are created stopped (`enabled=false`).
- Start/stop is explicit from Bot Lab or the Futures Paper Bots tab.
- Each account persists: balance, fees, funding, day-start equity, last entry minute, last scan time, last signal count.
- Positions persist: symbol, side, quantity, entry, margin, leverage, stop, TP, liquidation, time stop, fees, funding, confidence, reason.
- Decisions persist: open/close action, confidence, reason, source scores, order-book imbalance, on-chain score.
- Snapshots persist equity/margin/unrealized curves for charts.

### 11.2 Strategy registry

`src/nexus/execution/strategies.py` defines the shared strategy parameters.

| Model | Entry threshold | Min technical long | Min technical short | Shorts | Trend filter | TP | Stop | Default hold |
|---|---:|---:|---:|---|---:|---|---:|
| Momentum Rules | 0.20 | 0.80 | 0.95 | No | Yes | 1R | 8× ATR, clamp 2–3% | 30 min |
| Event & Sentiment | 0.30 | 0.70 | 0.95 | No | No | 1R | 8× ATR, clamp 2–3% | 30 min |
| Ensemble ML | 0.18 | 0.70 | 0.70 | Yes | No | 1R | 8× ATR, clamp 2–3% | 30 min |

Momentum and Event & Sentiment are long-biased because pure 1m technical/news shorts were negative after fees in the holdout. Ensemble trades both sides and requires model probability + technical confirmation.

### 11.3 Timeframes and plan

Each account has a `timeframe` field:

| Timeframe | Mode | Max hold |
|---|---|---:|
| `1s` | Tick momentum over the mark history | 30 seconds |
| `1m` | Candle strategy | 30 minutes |
| `5m` | Candle strategy | 60 minutes |
| `15m` | Candle strategy | 120 minutes |
| `30m` | Candle strategy | 240 minutes |
| `1h` | Candle strategy | 480 minutes |

The UI displays a plan derived from the account + strategy:

- Entry rule
- Stop rule
- Take-profit rule
- Maximum hold
- Risk %
- Leverage
- Scan cadence

The 1s mode uses live mark ticks, not historical 1s candles. It enters with short-term tick momentum, uses the `scalp_05` bracket (0.5% TP / 0.3% stop, 5-minute max hold), caps at 3 positions, and is subject to the EV gate.

### 11.4 Bot execution loop

```mermaid
sequenceDiagram
    participant SCH as Scheduler
    participant BOT as Bot engine
    participant DB as SQLite
    participant Q as Query layer
    participant FEED as Mark feed
    SCH->>BOT: run_bots(exclude 1s) every 15s
    SCH->>BOT: run_tick_bots(only 1s) every 1s
    BOT->>DB: load enabled accounts + open positions
    loop each account
        BOT->>DB: check stop/TP/liquidation/time stop
        alt 1s account
            BOT->>FEED: quote + history
            BOT->>BOT: tick momentum candidates
        else candle account
            BOT->>Q: market rows for account timeframe
            Q->>DB: candles
            BOT->>BOT: evaluate strategy candidate
        end
        BOT->>DB: opposite-signal exits
        BOT->>DB: open up to N positions (risk gates)
        BOT->>DB: decision + snapshot
    end
```

Scan cadence:

- **1s accounts:** tick runner every 1 second; one new position per second; max 3 open.
- **Candle accounts:** runner every 15 seconds; max 3 new positions per cycle; one position per asset.
- **Exits:** checked on every bot cycle; the manual futures stop checker runs every 5 seconds.
- **Candle refresh:** 1m every 30 seconds; active higher bot timeframes every 120 seconds.

### 11.5 Live-only overlays

These are used by the live bot engine but are **not** part of the historical replay:

- **Order-book depth imbalance** — vetoes a long against a heavy ask wall and a short against a heavy bid wall. Skipped for the 1s demo to avoid holding a SQLite transaction during an HTTP call.
- **BTC/ETH on-chain activity** — mild context veto for those two assets only.

This separation is deliberate: historical order-book depth does not exist, so the replay does not pretend to use it.

### 11.6 Holdout replay

`src/nexus/execution/bot_backtest.py`:

- Loads the 3-class model's holdout Parquet.
- Loads historical news/AI events, derivatives metrics, and macro observations.
- Builds per-asset feature arrays and event-decay series.
- Replays all three strategies on identical dates, costs, and starting balances.
- Applies fees, slippage, funding, stops, TP, time stops, daily loss, margin/notional caps.
- Writes `data/bot_backtest.json` and exposes it at `/api/bots/backtest`.

Screening replay results (Nov 23–28, 2026):

| Model | Net | Win rate | PF | Max DD | Trades | Long / Short |
|---|---:|---:|---:|---:|---:|---:|
| Momentum Rules | +$320.55 | 47.54% | 1.341 | −2.01% | 183 | 183 / 0 |
| Event & Sentiment | +$62.75 | 40.91% | 1.280 | −0.99% | 44 | 44 / 0 |
| Ensemble ML | +$305.24 | 49.39% | 1.405 | −1.66% | 164 | 42 / 122 |

**Caveat:** the model never trained on the holdout dates, but the strategy thresholds were selected on this window. Treat the replay as a screening test; the live seven-day paper run is the real check.

### 11.7 Current 1s demo caveat

The 1s tick scalper is intentionally experimental. It now uses the `scalp_05` bracket (0.5% TP / 0.3% stop, 5-minute max hold) and must pass the EV gate. The earlier 0.15% target was below fee+slippage breakeven and produced negative live paper results. The 1s demo remains separate from the selective 1m/5m strategies.

### 11.8 EV gate and bracket manager (Phase B)

The first scalping-improvement release adds:

- **Fee-aware EV gate** (`src/nexus/execution/ev_gate.py`): computes expected gross move from `p_win`, target, and stop; subtracts entry/exit fees, two-sided slippage, and expected funding; requires `TP >= min_tp_cost_multiple * cost`; the 1s timeframe also requires non-negative net edge. Every accepted/rejected candidate is written to `ev_decisions`.
- **Bracket manager** (`src/nexus/execution/brackets.py`): presets `scalp_05` (0.5/0.3), `scalp_03` (0.3/0.2), and `volatility_scaled`; builds entry/stop/TP atomically; stores `bracket_id`; checks that the stop is within a configurable fraction of the liquidation distance.
- **Break-even** moves the stop to entry plus round-trip costs after price travels a configurable fraction of the way to target.
- **Unprotected-position audit** runs every 5 minutes and logs a warning event if a bot or manual futures position lacks a stop or TP.

The candle-timeframe bots currently enforce the TP/cost multiple and log net edge for calibration; the 1s timeframe enforces the probability edge immediately. This staged rollout avoids discarding the existing 1m/5m strategies before their hit-rate calibration is available.

---

### 11.9 Microstructure and maker-first execution (Phase E)

Phase E adds a shared microstructure path used by both live bots and replay:

- `src/nexus/intelligence/microstructure.py` computes spread, book imbalance, book-pressure change, 1s/5s/30s trade imbalance, trade intensity, 30s realized volatility, mark-vs-mid basis, best bid/ask, depth, and a composite microstructure score from recorded 1s snapshots.
- Only rows at or before the requested `now` are visible, so replay cannot use future data.
- `StreamingService` keeps a 120-second per-symbol snapshot history and exposes `microstructure(symbol)`.
- Live bot signals use the same function; recorded Parquet can be loaded with `load_stream_snapshots` for replay.
- Spread, book imbalance, and trade imbalance act as entry filters; values are recorded in `bot_decisions.sources_json`.

Execution modes are configurable via `bots.execution_mode`:

- `taker` — current behavior.
- `maker_post_only` — enter at best bid/ask; skip if the last trade does not cross the limit.
- `maker_then_taker` — try maker first, fall back to taker when no maker fill is detected.

Paper maker/taker accounting:

- Maker entries use the maker fee and no entry slippage.
- Take-profit exits can use maker fee when `bots.maker_tp=true`; stops/time stops stay taker.
- `entry_mode`, `exit_mode`, maker fill rate, and maker TP rate are stored and shown in telemetry.
- The fill model is a deterministic 1-second approximation, not a queue-position-accurate exchange simulator. It logs the mode so maker-vs-taker results can be compared honestly.

## 12. API layer

FastAPI exposes JSON under `/api`. The app is synchronous SQLAlchemy inside FastAPI's threadpool, with in-process caches for expensive market scans.

### 12.1 Conventions

- Base URL: `http://127.0.0.1:8000/api`
- No authentication; loopback only.
- Response models are Pydantic schemas in `api/schemas.py`.
- Errors use FastAPI's `{"detail": "..."}` shape.
- Mutations invalidate the frontend GET cache.
- CORS is configured for local dashboard origins and proxied same-origin requests.
- OpenAPI docs: `http://127.0.0.1:8000/docs`

### 12.2 Route groups

| Group | Examples | Purpose |
|---|---|---|
| Meta/health | `/meta`, `/health`, `/system/events`, `/streaming/status` | Runtime status, event feed, websocket/recorder health |
| Market | `/markets`, `/assets/candles`, `/assets/detail` | Spot market data and charts |
| Intelligence | `/intelligence/technical`, `/intelligence/news`, `/intelligence/derivatives`, `/intelligence/onchain`, `/intelligence/macro` | Source dashboards |
| Predictions | `/intelligence/predictions`, `/intelligence/directional` | Legacy binary + 3-class models |
| Signals/risk | `/intelligence/signals`, `/risk/status`, `/risk/kill-switch` | Aggregated signals and gates |
| Spot paper | `/paper/account`, `/paper/orders`, `/paper/orders/{id}/approve`, `/paper/positions/{id}/close` | Spot simulation |
| Futures | `/futures/market`, `/futures/account`, `/futures/orders`, `/futures/ticks`, `/futures/orderbook`, `/futures/signals` | Manual futures terminal |
| Bots | `/bots`, `/bots/{key}`, `/bots/{key}/start`, `/bots/{key}/stop`, `/bots/{key}/config`, `/bots/{key}/signals`, `/bots/backtest` | Bot Lab and Bots tab |
| News AI | `/news/{id}/translate`, `/news/{id}/analyze` | On-demand translation/interpretation |
| Observation | `/observation/status` | Phase 15 gate |

See [API.md](API.md) for the full endpoint catalog and examples.

### 12.3 Caching

- Spot market rows: 120-second in-process cache keyed by DB + timeframe.
- Futures market rows: 25-second cache keyed by DB + timeframe.
- Health summary: 30-second cache.
- Frontend GET cache: default 30 seconds, with per-call TTL and polling overrides.
- The cache warmer recomputes spot/futures rows every 60 seconds.
- Mutations call `clearJsonCache()` in the frontend to avoid stale account/risk data.

---

## 13. Frontend architecture

### 13.1 Stack and structure

- React 18 + TypeScript + Vite.
- `App.tsx` uses `React.lazy` route-level code splitting.
- `Layout.tsx` supplies the sidebar, top bar, and paper-mode badge.
- `api.ts` provides cached `getJson`, mutation `sendJson`, and cache invalidation.
- `hooks/useApi.ts` handles loading, polling, TTL, and reload.
- Charts: `lightweight-charts` for the single-asset price chart; Recharts for portfolio/asset analytics.
- Styling: one global dark theme in `styles.css`, with OKX/Binance-inspired futures terminal layout.

### 13.2 Routes

| Route | Page | Purpose |
|---|---|---|
| `/` | Overview | Account, regime, opportunities, engines, news, health |
| `/markets` | Markets | 44-asset market table |
| `/asset` | AssetDetail | Price chart, indicators, asset intelligence |
| `/intelligence` | Intelligence | Technical, news, on-chain source views |
| `/predictions` | Predictions | 3-class long/short/neutral table + holdout metrics |
| `/newsroom` | Newsroom | News list/detail, translation, AI analysis |
| `/health` | SystemHealth | API/data/model/engine health |
| `/paper` | Spot paper | Spot ticket, positions, orders |
| `/futures` | Futures terminal | Chart, order book, trade ticket, positions/orders/signals/bots tabs |
| `/bots` | Bot Lab | Three-bot comparison, backtest, start/stop, equity curves |
| `/portfolio` | Portfolio & risk | Equity, exposure, drawdown, risk |
| `/backtesting` | Backtesting | Research backtest views |
| `/research` | Research | Obsidian notes/daily reports |
| `/model-lab` | ModelLab | Model metrics and artifacts |

### 13.3 Futures terminal layout

- **Left:** lightweight-charts candlestick chart with `1s`, `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1D`.
- **Center:** live order book (10 levels), bid/ask ratio.
- **Right:** trade ticket (long/short, margin, leverage, stop, TP, auto-paper, queue/quick).
- **Bottom tabs:** Positions, Open orders, Order history, Signals, Bots.
- **Bots tab:** each bot card has timeframe selector, plan, metrics, open positions with stop/TP, Start/Stop, and “Use top signal”.
- **Trades tab:** reverse-chronological closed bot trades, bot/result filters, CSV export, and a trade card with entry/exit, size, margin, leverage, fees, funding, P&L, EV numbers, and bracket ID.
- **Chart overlays:** bot entry/exit markers, clickable to open the trade card, plus live bracket lines for open positions of the selected symbol.
- **Bot telemetry:** today's P&L, rolling win rate vs break-even win rate, profit factor, average fee, EV rejection count, streaming latency, and recorder health.
- **Deep link:** `/futures?tab=bots` opens the Bots tab directly; `?symbol=BTC/USDT` selects a market.

### 13.4 Data refresh behavior

| Data | Refresh |
|---|---|
| Futures account | 1 second |
| Futures market/quotes | 1 second |
| Order book | 1 second |
| 1s ticks | 1 second |
| 1m candles | 10 seconds |
| Manual futures signals | 6 seconds |
| Bot summaries | 5 seconds |
| Bot backtest | 60 seconds |
| Predictions | 30 seconds |
| Health | 15–30 seconds |

---

## 14. Scheduler catalog

| Job ID | Interval | Purpose |
|---|---|---|
| `refresh_market_snapshots` | 15 min | Binance tickers → `market_snapshots` |
| `refresh_news` | 15 min | RSS fetch, dedupe, classify, map assets, optional AI |
| `refresh_derivatives` | 15 min | Funding/OI/positioning |
| `refresh_onchain` | 30 min | BTC/ETH metrics |
| `refresh_macro` | 60 min | DXY/SPX/US10Y |
| `maintain_paper_portfolio` | 5 min | Spot stop checks + portfolio snapshot |
| `check_futures_stops` | 5 s | Manual futures stop/TP/liquidation |
| `snapshot_futures_portfolio` | 1 min | Manual futures equity curve |
| `refresh_futures_candles` | 30 s | 1m candle refresh |
| `run_bot_traders` | 15 s | Candle-timeframe bots |
| `run_tick_bot_traders` | 1 s | 1s tick bots |
| `refresh_bot_timeframes` | 120 s | 5m/15m/30m/1h candles for active bots |
| `audit_brackets` | 300 s | Warn if any open position lacks a stop or take-profit |

`max_instances=1` and `coalesce=True` prevent overlapping runs. A high-frequency job can skip a tick when the previous run is still active; that is expected and visible in logs.

---

## 15. AI router and Obsidian

### AI router

- Providers: OpenCode Go (`deepseek-v4.1-flash`, `reasoning_effort=max`) or DeepSeek.
- Disabled by default unless a key and base URL are present.
- Per-day call budget persisted in `ai_call_log`.
- Prompt versioning and JSON-schema validation.
- Calls are logged with provider, model, event, status, latency, tokens, and error.
- AI is used for:
  - news interpretation,
  - translation to English,
  - optional backfill (`news-ai`).
- AI never constructs or approves orders.

### Obsidian

- Optional Local REST API connector.
- Writes event notes and daily reports into the configured vault.
- Health check via `obsidian-health`.
- Not part of the trading decision path.

---

## 16. Configuration and secrets

Precedence (highest first):

1. Explicit constructor arguments (tests)
2. `NEXUS_*` environment variables (nested with `__`)
3. `.env`
4. `config/settings.yaml`
5. Field defaults

Secrets live in `.env` and `Secrets`; they are never serialized into API responses or logs.

Key config groups:

- `app` — loopback host/port, dashboard origin, environment
- `trading` — spot paper limits
- `futures` — manual futures limits, fees, funding, mark feed
- `bots` — bot risk, leverage, cooldowns, cycle limits
- `providers` — Binance/CoinGecko timeouts and retry policy
- `universe` — asset filtering
- `analysis` — base timeframe, feature window, scheduler
- `ai` — provider/model/budget
- `news`, `macro`, `obsidian`, `storage`, `logging`

---

## 17. Observability and health

- `/api/health` — API, scheduler, database, data freshness, engine status.
- `/api/system/events` — recent system events (warnings, data quality, trades, AI failures).
- `/api/observation/status` — Phase 15 days elapsed/remaining.
- `logs/api.err` and `logs/api.out` — process-level diagnostics.
- `logs/nexus.log` — rotating application log.
- Bot diagnostics: `last_scan_at`, `last_signal_count`, `best_technical`, decisions, snapshots.
- Frontend health page aggregates data/model/engine status.

---

## 18. Testing and QA

- `pytest` with 62 tests covering settings, clients, candles, indicators, features, intelligence, news, AI actions, API, execution, and bots.
- `ruff` for lint/format.
- `tsc -b && vite build` for the frontend.
- API health and endpoint smoke checks.
- Manual screenshot/build verification for major UI changes.
- Every release is followed by a Phase 15 observation reset; the seven-day clock is never compressed.

---

## 19. Safety and security

- `assert_paper_mode()` runs at startup and rejects:
  - `trading.mode != "paper"`
  - `live_trading_enabled = true`
  - `leverage_enabled = true`
  - non-loopback API host
- `trading.leverage_enabled` is reserved for spot; futures leverage is paper-only.
- Kill switch: `data/STOP_TRADING` blocks new orders.
- Daily loss limits block new entries after the cap.
- Secrets are separate from settings and never returned.
- CORS is limited to local dashboard origins.
- No exchange trading keys are read or used.
- AI cannot call execution functions.
- Provider payloads are treated as untrusted input and validated before storage.

---

## 20. Deployment and runbook

### Local development

```powershell
# Backend
.\.venv\Scripts\python.exe -m uvicorn nexus.main:app --host 127.0.0.1 --port 8000

# Frontend dev server
cd frontend
npm run dev
```

### Production-style local preview

```powershell
cd frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 5173
```

### One-command scripts

- `scripts\start_all.bat` — API + built dashboard
- `scripts\start_all_dev.bat` — API + Vite dev server
- `scripts\start_backend.bat`
- `scripts\start_frontend.bat`
- `scripts\start_frontend_prod.bat`
- `scripts\stop_all.bat`
- `scripts\bootstrap_data.bat`
- `scripts\refresh_data.bat`
- `scripts\run_tests.bat`

See [OPERATIONS.md](OPERATIONS.md) for the full runbook.

---

## 21. Known limitations and deferred work

| Area | Limitation |
|---|---|
| Social intelligence | Phase 7 deferred; free Reddit RSS is rate-limited and paid social APIs are prohibited. |
| Order-book history | Only live depth is available; historical depth is not stored, so bot replays exclude the order-book veto. |
| On-chain coverage | BTC/ETH only; not a broad cross-asset feature. |
| 1s candles | Synthetic from spot 1s klines + live marks; not native futures 1s candles. |
| 1s strategy | High fee drag; currently experimental and not part of the positive holdout replay. |
| Model accuracy | 3-class holdout accuracy ~51%; used as one input, not a standalone edge. |
| Short side | Pure 1m technical/news shorts were negative after fees in the holdout; Momentum/Sentiment are long-biased. |
| Live trading | Intentionally unavailable. |
| Phase 15 | Requires seven continuous real days; every code release resets the observation clock. |
| CORS | Direct cross-origin `PATCH` would need explicit CORS method inclusion; the bundled app uses the same-origin Vite proxy. |
| SQLite contention | High-frequency 1s bots can create write contention; HTTP calls inside a bot transaction were removed for the tick path. |
| Futures mark/trade streams | In this environment, Binance USD-M `markPrice`/`aggTrade` streams have not delivered messages; the service uses futures book/depth plus spot `aggTrade`, with REST mark/funding fallback. |

---

## 22. File map

```text
config/settings.yaml                 Typed runtime configuration
src/nexus/api/app.py                 FastAPI factory, lifespan, scheduler/feed wiring
src/nexus/api/routes.py              HTTP endpoints
src/nexus/api/queries.py             Market/health/news query and cache layer
src/nexus/api/schemas.py             Pydantic response models
src/nexus/core/settings.py           Typed settings + secrets
src/nexus/core/safety.py             Paper-only startup guard
src/nexus/core/scheduler.py          APScheduler jobs
src/nexus/core/observation.py        Phase 15 gate reader
src/nexus/adapters/                  Provider clients
src/nexus/ingestion/                 Universe/candles/news/derivatives/onchain/macro
src/nexus/streaming/                 Websocket ingest + 1s Parquet market recorder
src/nexus/intelligence/              Features, signals, futures signals
src/nexus/quant/                     Datasets, labels, models, backtest
src/nexus/execution/paper.py         Spot paper engine
src/nexus/execution/futures_paper.py Manual futures paper engine
src/nexus/execution/bots.py          Bot Lab engine
src/nexus/execution/strategies.py    Shared bot strategy parameters
src/nexus/execution/bot_backtest.py  Holdout replay
src/nexus/storage/models.py          SQLAlchemy schema
src/nexus/storage/repositories.py    Persistence helpers
src/nexus/ai/                        Providers, router, news actions, Obsidian
src/nexus/cli.py                     Operational CLI
frontend/src/App.tsx                 Route map
frontend/src/api.ts                  Cached GET / mutating POST-PATCH-DELETE client
frontend/src/hooks/useApi.ts         Polling/TTL hook
frontend/src/pages/                  Dashboard pages
frontend/src/components/             Layout, charts, cards, badges
tests/unit/                          Unit/integration tests
docs/                                This documentation set
```

---

## 23. Sequence: manual futures order

```mermaid
sequenceDiagram
    participant U as User
    participant F as FuturesPaper.tsx
    participant A as FastAPI
    participant R as Risk engine
    participant M as Mark feed
    participant D as SQLite

    U->>F: Select symbol/side/margin/leverage
    F->>A: POST /api/futures/orders
    A->>R: _check_risk(...)
    R->>D: load account, positions, daily PnL
    R-->>A: pass / FuturesPaperError
    A->>M: mark + funding
    A->>D: insert FuturesOrder(pending)
    A-->>F: order queued

    U->>F: Approve
    F->>A: POST /api/futures/orders/{id}/approve
    A->>R: re-check risk
    A->>M: current mark
    A->>D: insert FuturesFill + FuturesPosition
    A-->>F: position open

    loop every 5 seconds
        A->>M: mark price
        A->>D: check stop/TP/liquidation
    end

    U->>F: Close
    F->>A: POST /api/futures/positions/{id}/close
    A->>D: exit fill, fees, funding, realized PnL
    A-->>F: closed
```

---

## 24. Sequence: bot cycle

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant B as Bot engine
    participant Q as Query layer
    participant D as SQLite
    participant M as Mark feed

    S->>B: run_bots / run_tick_bots
    B->>D: load accounts, positions, decisions
    loop each enabled account
        B->>D: check stop/TP/liquidation/time stop
        alt candle timeframe
            B->>Q: market rows(timeframe)
            Q->>D: candles
            B->>B: evaluate strategy
        else 1s timeframe
            B->>M: quotes + short history
            B->>B: tick momentum
        end
        B->>D: close opposite signals
        B->>D: open positions within risk caps
        B->>D: persist decision + snapshot
    end
```

---

## 25. Sequence: news AI analysis

```mermaid
sequenceDiagram
    participant U as User
    participant UI as Newsroom
    participant A as FastAPI
    participant AI as AI router
    participant P as Provider
    participant D as SQLite

    U->>UI: Analyze / Translate
    UI->>A: POST /api/news/{id}/analyze
    A->>AI: NewsAIAnalyzer.analyze
    AI->>D: check daily budget
    AI->>P: JSON-schema prompt
    P-->>AI: analysis JSON
    AI->>AI: validate + normalize
    AI->>D: update news event + AI call log
    A-->>UI: updated event
```

---

*End of architecture document.*
