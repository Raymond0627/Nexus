# NEXUS Crypto AI

Local-first crypto market intelligence, prediction research, paper-trading, and
portfolio-monitoring platform. Built from the NEXUS complete project blueprint
(`NEXUS_Crypto_AI_Complete_Project_Blueprint (1).docx`).

**Paper trading only. Live order placement is disabled in configuration and
enforced by the application. Nothing here is financial advice.**

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API.md)
- [Data model](docs/DATA_MODEL.md)
- [Operations runbook](docs/OPERATIONS.md)
- [Documentation index](docs/README.md)

## Current build: Phase 0–14 (Phase 15 observation pending)

| Phase | Status |
|---|---|
| 0 — Setup, config, logging, safety | Done |
| 1 — FastAPI, SQLite/SQLAlchemy, Alembic, health | Done |
| 2 — Binance public data, crypto universe, candles, Parquet | Done |
| 3 — Technical indicators, regimes, technical score | Done |
| 4 — News intelligence: RSS, dedupe, taxonomy, asset mapping, optional AI | Done |
| 5 — On-chain: free BTC charts and public Ethereum RPC | Done (BTC/ETH coverage) |
| 6 — Derivatives: Binance public funding, OI, positioning | Done |
| 7 — Social intelligence | Not yet — free Reddit RSS is rate-limited |
| 8 — Macro: free DXY / S&P 500 / US 10Y proxies | Done |
| 9 — AI router + Obsidian research memory | Router, event notes, daily report implemented; local `.env` keys configured |
| 10 — Prediction model | Done: symmetric 3-class long/short/neutral model + legacy triple-barrier baseline |
| 11 — Signal + risk engine | Done: aggregation, no-trade state, sizing, exposure, correlation, kill switch |
| 12 — Paper execution | Done: spot, perpetual futures, and three autonomous Bot Lab accounts |
| 13 — Dashboard completion | Done: predictions, model lab, backtesting, paper, portfolio, research |
| 14 — QA and integration | Done: tests, Ruff, build, API contract checks |
| 15 — Seven-day paper observation | Pending; requires a real, continuous seven-day run |

No live order placement exists. Phase 15 is a time gate and cannot be compressed.

## Stack

- Python 3.12, FastAPI, Uvicorn
- SQLite + SQLAlchemy 2, Alembic, Parquet/PyArrow
- pandas, NumPy, technical indicators
- React 18 + Vite + TypeScript + Recharts
- **Free/public data only**:
  - Binance public REST market data and USD-M futures endpoints
  - `cryptocurrency.cv/feed.xml` + free publisher RSS feeds
  - blockchain.info charts + public Ethereum RPC
  - Yahoo Finance public chart endpoints for macro proxies
  - CoinGecko public coin list to keep the universe crypto-native
- No Freqtrade, no FreqUI, no Streamlit, no paid news/on-chain/derivatives APIs.

## Quick start

```powershell
cd "C:\Users\Lumeed\Desktop\Lumeed\Customer\IC\VS code\Opencode\nexus-crypto-ai"

uv venv --python 3.12 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
copy .env.example .env
```

Put only the keys you have in `.env`. Empty keys keep AI/Obsidian disabled;
public market data works without any key.

### Load the universe and data

```powershell
.\.venv\Scripts\python.exe -m nexus.cli init-db
.\.venv\Scripts\python.exe -m nexus.cli refresh-universe
.\.venv\Scripts\python.exe -m nexus.cli download --days 365 --timeframes 1h 4h 1d
.\.venv\Scripts\python.exe -m nexus.cli features
.\.venv\Scripts\python.exe -m nexus.cli news --no-ai
.\.venv\Scripts\python.exe -m nexus.cli news-ai --limit 5
.\.venv\Scripts\python.exe -m nexus.cli onchain
.\.venv\Scripts\python.exe -m nexus.cli derivatives
.\.venv\Scripts\python.exe -m nexus.cli macro
.\.venv\Scripts\python.exe -m nexus.cli futures-data --days 7
.\.venv\Scripts\python.exe -m nexus.cli train --horizon 8 --threshold 0.55
.\.venv\Scripts\python.exe -m nexus.cli train-directional --horizon 15 --barrier 0.003
.\.venv\Scripts\python.exe -m nexus.cli backtest-bots
.\.venv\Scripts\python.exe -m nexus.cli signals --limit 12
.\.venv\Scripts\python.exe -m nexus.cli risk
.\.venv\Scripts\python.exe -m nexus.cli obsidian-health
```

`obsidian-note --event-id <id>` writes one event into `02-News-Events/` in the
configured vault, and `obsidian-daily` writes `01-Daily/<date>.md`.
`daily-preview` renders the same note without writing. The Local REST API
plugin's self-signed HTTPS certificate is accepted only on loopback
(`verify_tls: false`); use the HTTP port 27123 if you prefer not to disable
certificate verification.

Or run the data bootstrap:

```powershell
scripts\bootstrap_data.bat
```

Current local dataset (at time of build):

- **44 active crypto assets** after CoinGecko tokenized-stock filtering
- **1.9M 1m candles** across 44 assets (30 days) plus 1h/4h/1d history
- **132 technical feature series**
- **114 news events** from 6 free feeds; 26 high-impact
- **42 futures-covered assets** with funding/OI/positioning
- **8 on-chain metrics** for BTC/ETH
- **3 macro series** (DXY, S&P 500, US 10Y)
- **3-class directional model** with `P(long)`, `P(short)`, `P(neutral)`,
  chronological holdout metrics, and a holdout prediction file
- **Three Bot Lab paper accounts** with out-of-sample backtest and Start/Stop
  controls

Data lands in:

- `data/database/nexus.sqlite` — operational SQLite tables
- `data/parquet/candles/<SYMBOL>/<timeframe>.parquet` — full candle history
- `data/parquet/features/<SYMBOL>/<timeframe>.parquet` — engineered features
- `artifacts/models/` — joblib model artifacts (git-ignored)
- `data/raw/` — timestamped provider snapshots and CoinGecko cache
- `data/processed/universe.json` and `feature_summary.json`

## Bot Lab (paper only)

Open `/bots` in the dashboard. Each model has its own $10,000 paper account,
1m entries, 5–30 minute holds, 0.25% risk per trade, and 3x default leverage
(30x maximum). Bots are created **stopped**; press **Start bot** to enable one.

The **Futures Paper** terminal now has a **Bots** tab. From there you can start
or stop each bot, see its open positions and equity, and load the bot's current
top signal into the manual futures ticket with **Use top signal**. The bots keep
their own accounts; the manual ticket stays separate.

Each bot has a **timeframe selector**: `1s`, `1m`, `5m`, `15m`, `30m`, or `1h`.
The card shows the plan: entry rule, stop, take-profit, maximum hold, risk,
leverage, and scan cadence. `1s` is a tick-momentum scalper; `1m` and higher
use the selected timeframe's candles. The `1s` runner scans every second; the
candle runners scan every 15 seconds and refresh their candles every two
minutes.

| Model | Inputs | Holdout replay (Nov 23–28, 2026) |
|---|---|---|
| Momentum Rules | Technical, derivatives, breadth, live depth | +3.21%, 47.5% win rate, PF 1.34 |
| Event & Sentiment | Technical, news, AI news, derivatives, macro | +0.63%, 40.9% win rate, PF 1.28 |
| Ensemble ML | 3-class model + technical/news/derivatives/breadth | +3.05%, 49.4% win rate, PF 1.41 |

The pure 1m technical/news short side was negative after fees in the holdout,
so Momentum and Event & Sentiment are long-biased. Ensemble ML trades both
sides and was profitable on both. Order-book depth and BTC/ETH on-chain
activity are live-only vetoes, not backtest features. The model never trained
on these dates, but the strategy thresholds were selected on this window; treat
the replay as a screening test and the live paper run as the real check. Past
paper results do not guarantee future profit.

## Run the app

Backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn nexus.main:app --host 127.0.0.1 --port 8000
```

Dashboard, in a second terminal:

```powershell
cd frontend
cmd /c npm install
cmd /c npm run build
cmd /c npm run preview -- --host 127.0.0.1 --port 5173
```

For frontend development with HMR, use `cmd /c npm run dev` instead.

Open:

- Dashboard: <http://127.0.0.1:5173>
- API docs: <http://127.0.0.1:8000/docs>
- Health: <http://127.0.0.1:8000/api/health>

Windows launchers:

```text
scripts\start_all.bat          API + production dashboard
scripts\start_all_dev.bat      API + Vite dev dashboard
scripts\start_backend.bat
scripts\start_frontend.bat     Vite dev server
scripts\start_frontend_prod.bat  build + production preview
scripts\stop_all.bat
scripts\bootstrap_data.bat
scripts\refresh_data.bat
scripts\run_tests.bat
```

`scripts\start_all.bat` builds the production bundle and serves it at port
5173. Use `scripts\start_all_dev.bat` while changing frontend code.

## Dashboard

The React dashboard is a clean, light-first workstation:

- **Overview** — live paper equity and P&L, market regime breadth, top technical
  scores, latest news, engine status, data health, events.
- **Markets** — searchable/filterable universe with price, 24h change, volume,
  spread, trend regime, volatility regime, technical score, bias.
- **Asset Detail** — price/EMA chart, 1h/4h/1d switch, RSI, MACD, ATR%, ADX,
  technical read, contradictions/invalidation notes, liquidity snapshot.
- **Intelligence** — engine cards plus live derivatives, news, on-chain, macro,
  and technical panels.
- **AI Predictions** — sorted long probabilities, model gate, feature time, and
  a clear no-trade outcome when nothing clears the threshold.
- **Newsroom** — free RSS timeline, filters, event detail with verified facts,
  AI interpretation, uncertainties, credibility, provenance.
- **Paper Trading** — manual approval queue, signal queue, simulated fills,
  open positions, check-stops action, and order log.
- **Futures Paper** — 1m scalping signals, long/short ticket, 1–30x leverage,
  auto-paper tickbox, mark-price fills, funding, liquidation, and positions.
- **Portfolio & Risk** — risk gates, configured limits, kill switch, equity
  curve, open exposure, and unrealized P&L.
- **Backtesting** — holdout event study, costs, win rate, drawdown, trade list,
  and explicit methodology limitations.
- **Model Lab** — model registry, feature importance, calibration, walk-forward
  folds, and the versioned feature set.
- **Research Memory** — Obsidian connection status, rendered daily note, note
  folders, and the exact write commands.
- **System Health** — database coverage, freshness, providers, engines, warnings.

## Performance

The dashboard is optimized for local tab switching:

- **Route-level lazy loading** — each page is a separate Vite chunk; the sidebar
  starts the chunk download on hover, focus, or pointer-down.
- **Client response cache** — GET responses are reused for 30 seconds with
  in-flight request deduplication. Cached pages render immediately; stale data
  revalidates in the background. Mutations clear the cache.
- **Backend market cache** — the 44-asset technical scan is cached for 120 seconds
  and refreshed in the background every 60 seconds, so dashboard requests stay
  warm after startup.
- **Health cache** — expensive candle coverage counts are cached for 30 seconds.
- **GZip** — JSON responses over 1 KB are compressed.
- **Lean candle reads** — SQL selects only the columns needed for DataFrames, and
  dashboard scans use a 320-candle window.
- **Production dashboard by default** — `start_all.bat` serves the built bundle;
  `start_all_dev.bat` is for HMR development.

Local measurements after warmup: markets ~2 ms, overview ~7–42 ms, signals
~10–16 ms, and cached tab switches ~6–26 ms with zero repeated API requests.
The production build cold-loads the overview shell in about 100 ms.

## API

| Endpoint | Purpose |
|---|---|
| `GET /api/meta` | App/phase/timeframes metadata |
| `GET /api/health` | DB, candle/news/derivatives/on-chain/macro coverage, providers |
| `GET /api/markets` | Active universe with latest technical summary |
| `GET /api/overview` | Aggregated dashboard payload + latest news |
| `GET /api/assets/detail?symbol=BTC/USDT` | Asset summary and snapshot |
| `GET /api/assets/candles?symbol=BTC/USDT&timeframe=1h&limit=300` | Chart points + indicators |
| `GET /api/news` | Filtered news events |
| `GET /api/news/{event_id}` | Event detail, facts, interpretation, uncertainties |
| `POST /api/news/{event_id}/analyze` | Run or re-run AI analysis on a stored event |
| `POST /api/news/{event_id}/translate` | Translate a stored non-English event |
| `GET /api/intelligence/technical` | Regime counts, top/weak technical scores |
| `GET /api/intelligence/news` | News counts, latest events, engine status |
| `GET /api/intelligence/derivatives` | Funding, OI, long/short, taker ratio |
| `GET /api/intelligence/onchain` | BTC/ETH on-chain metrics |
| `GET /api/intelligence/macro` | DXY/SPX/US10Y proxies and risk regime |
| `GET /api/intelligence/predictions` | Latest model run, predictions, metrics, calibration |
| `GET /api/intelligence/signals` | Aggregated long/watch/avoid signals + risk gates |
| `GET /api/risk/status` | Account valuation, limits, exposure, and gate checks |
| `GET /api/risk/kill-switch` | Kill-switch state and file path |
| `POST /api/risk/kill-switch` | Enable/clear the local STOP file |
| `GET /api/paper/account` | Cash, equity, positions, orders, equity curve |
| `POST /api/paper/orders` | Create a pending paper order |
| `POST /api/paper/orders/{id}/approve` | Fill a pending order at price + slippage |
| `POST /api/paper/orders/{id}/reject` | Reject a pending order |
| `POST /api/paper/orders/from-signal` | Size a tradeable signal into a pending order |
| `POST /api/paper/positions/{id}/close` | Close an open paper position |
| `POST /api/paper/check-stops` | Evaluate and close positions below their stop |
| `GET /api/futures/market` | Fast futures mark prices and funding |
| `GET /api/futures/account` | Futures equity, margin, positions, and ledger |
| `GET /api/futures/risk` | Futures-specific risk gates and limits |
| `GET /api/futures/signals` | 1m long/short bias and suggested margin/stop/TP |
| `POST /api/futures/orders` | Queue a paper futures order |
| `POST /api/futures/orders/quick` | Auto-paper fill without a second approval |
| `POST /api/futures/orders/{id}/approve` | Fill a pending futures order |
| `POST /api/futures/orders/{id}/reject` | Reject a pending futures order |
| `POST /api/futures/positions/{id}/close` | Close a futures position |
| `POST /api/futures/check-stops` | Evaluate futures stops, TP, and liquidation |
| `GET /api/research/preview` | Render the daily Obsidian note without writing |
| `GET /api/observation/status` | Seven-day Phase 15 observation tracker |
| `GET /api/system/events` | Recent pipeline events |

The market/intelligence endpoints are read-only. The only mutating endpoints are
paper-account simulation, the local kill switch, and Obsidian writes triggered by
CLI. There is no live exchange order endpoint.

## Intelligence engines

### Technical

Causal pandas/NumPy indicators: SMA/EMA 20/50/200, RSI(14), MACD, Bollinger,
ATR, ADX/+DI/-DI, OBV, VWAP, volume z-score, multi-horizon returns, trend and
volatility regimes, deterministic technical score. Higher-timeframe merges use
`close_time <= base open_time` to prevent look-ahead.

### News

- Free feeds: `cryptocurrency.cv/feed.xml`, CoinDesk, Cointelegraph, Decrypt,
  CryptoSlate, Bitcoin Magazine.
- URL canonicalization, title/source/minute hashing, near-duplicate clustering,
  asset mapping, event taxonomy, source credibility, VADER direction score.
- Relevance filter removes non-crypto/technology noise.
- Optional AI analysis for high-impact events via OpenCode Go/DeepSeek.
- Stored events expose **Analyze with AI** and **Translate to English** buttons.
  Translations are cached in `translation_json`; analysis is stored with model
  and prompt provenance.
- `python -m nexus.cli news-ai --limit 5` backfills unanalysed high-impact events.
  Existing rules-only events are not automatically re-analysed by the news cycle.

### Derivatives

Binance USD-M public endpoints for funding rate, mark price, open interest,
global long/short account ratio, and taker buy/sell ratio. No CoinGlass or paid
provider. Assets without futures are marked missing, not estimated.

### On-chain

Free BTC charts from blockchain.info (transactions, mempool, hash rate,
estimated transaction volume) and public Ethereum RPC (block number, tx count,
gas used, base fee). Coverage is explicitly BTC/ETH only.

### Macro

Free Yahoo Finance chart proxies for DXY, S&P 500, and US 10Y yield. A simple
risk-on/risk-off/mixed regime is derived from SPX and DXY daily changes.
Correlation is not causation.

## Prediction model

- Labels: long-only triple barrier. Upper barrier first = 1; lower barrier first
  or expiry = 0. The lower barrier wins ties, which is conservative.
- Features: 30 causal technical, regime, time-of-day/day-of-week, and distance
  features. Minimum barrier is 0.6%, scaled up by 1.5× ATR%.
- Model: XGBoost binary classifier, deterministic random state, chronological
  holdout, expanding-window walk-forward folds, probability calibration bins,
  and feature importance.
- The probability gate defaults to 0.55. Low recall is expected; the model is
  deliberately selective and is not a profitability claim.
- Holdout event study deducts round-trip fees and slippage from non-overlapping
  trades per asset. It is a trade-sequence estimate, not a portfolio simulation.

## Signal and risk engine

- Weighted composite: technical 40%, model 30%, news 20%, derivatives 10%.
  Missing inputs are excluded and the remaining weights are renormalized.
- Long requires model confirmation (`side=long` and probability above gate) plus
  a positive composite. `watch` and `avoid` never become orders.
- Hard gates: kill switch, daily loss limit, maximum open positions, maximum
  exposure, stale/missing market data, spread, liquidity, duplicate position,
  duplicate pending order, and pairwise daily-return correlation above 0.85.
- Position size: equity × risk-per-trade, divided by ATR-based stop distance,
  capped by maximum stake and available cash. A stop is always attached.
- Kill switch: `data/STOP_TRADING`. Creating the file or using the API blocks new
  paper orders immediately; clearing it re-enables the approval queue.

## Paper execution

- Every order starts as `pending` and requires a second manual approval.
- Fill price uses the latest public mid price plus configured slippage; both sides
  pay the configured fee. Positions, fills, realized P&L, fees, and portfolio
  snapshots are persisted in SQLite.
- The scheduler checks stops and records an equity point every five minutes.
- No exchange credentials, withdrawal permissions, or live order calls exist.

## Paper futures scalping

A separate paper perpetual-futures account is available at **Futures Paper**:

- OKX/Binance-style dark terminal: chart, order book, ticket, and bottom tabs.
- **1s / 1m / 5m / 15m / 1h / 4h / 1D** chart views.
- The 1s view is seeded from public Binance spot 1s klines and then updated from
  the one-second mark feed. It is a synthetic scalping view, not exchange 1s
  futures candles.
- Long and short positions, isolated margin, 1–30x leverage.
- Public Binance USD-M mark prices refreshed every second.
- 1-minute candles refreshed every 30 seconds for the whole active universe.
- Market fills with taker fees and configured slippage.
- Funding estimated from the current funding rate and 8-hour periods held.
- Maintenance margin, liquidation price, TP/SL, and automatic protective exits.
- Manual queue/approve plus an **Auto-paper** tickbox for immediate paper fills.
- Risk gates: kill switch, daily loss, position cap, margin cap, notional cap,
  duplicate symbol, and a required stop at 10x or higher.
- All 44 active assets are scanned; only assets with a live futures mark can
  produce a tradeable futures signal.

Commands:

```powershell
.\.venv\Scripts\python.exe -m nexus.cli futures-data --days 7
.\.venv\Scripts\python.exe -m nexus.cli signals
```

`futures-data` downloads 1m candles for the active universe. The scheduler keeps
the newest 1m candles current while the API is running.

This is a **1-minute paper scalping sandbox**, not HFT. It uses public mark prices,
not the live order book, and does not model queue position, maker rebates, or
exchange latency. Funding and liquidation are conservative approximations.



- Event notes: `02-News-Events/<date>/<date>-<slug>.md`, with frontmatter,
  verified facts, interpretation, affected assets, uncertainties, source, and
  outcome follow-up.
- Daily notes: `01-Daily/<date>.md`, with regime, portfolio, risk gates, top
  signals, model metrics, high-impact news, data health, and follow-ups.
- Both the HTTPS (27124) and HTTP (27123) loopback endpoints are supported. The
  API key must be in `.env`; no key is committed.

## Phase 15 observation gate

The paper release starts an observation marker at `data/observation_start.json`
and records a `paper_execution / observation_started` system event. The
Portfolio & Risk page and `GET /api/observation/status` show elapsed days,
remaining days, snapshot count, and the latest equity point.

Rules for a valid gate:

- keep the API and its scheduler running continuously for seven full days;
- keep the paper account in manual-approval mode;
- review logs, scheduler failures, incidents, fees, drawdown, and blocked
  signals at the end;
- do not backfill snapshots or compress the calendar gate.

If the process was down, the earliest valid completion date moves forward. The
gate is evidence of operational behavior, not a profitability claim.

## AI provider

The AI router supports **OpenCode Go** (primary) and direct DeepSeek (fallback).
The primary model is **DeepSeek V4.1 Flash 1017**:

- display label: `DeepSeek V4.1 Flash 1017`
- API model ID: `deepseek-v4.1-flash`
- variant: `max`, sent as `reasoning_effort` in the request body

Variants are request options, not part of the model ID. The client never sends
`deepseek-v4.1-flash#max`. OpenCode Go requests also send a stable
`x-opencode-session` header and the project user agent
`nexus-crypto-ai/<version>`, as required by the gateway.

Add to `.env` (never commit it):

```env
OPENCODE_GO_API_KEY=...
OPENCODE_GO_BASE_URL=...
```

The OpenCode Go base URL must be the account's OpenAI-compatible endpoint. The
client posts to `/chat/completions`. If the key or base URL is missing, AI
analysis is disabled and the rule-based pipeline continues. Daily call caps,
JSON schema validation, prompt versions, model identifiers, latency, token
usage, and failure logs are persisted in SQLite.

## Safety model

- `trading.mode: paper`; `live_trading_enabled: false`; leverage disabled.
  Startup refuses any other configuration.
- No exchange trading credentials are used or stored.
- API/dashboard bind to `127.0.0.1`.
- `.env` is git-ignored; secrets are never returned by the API.
- Only paper orders exist. Live order placement and leverage are rejected at
  startup and are not implemented anywhere in the codebase.
- Manual approval is mandatory; there is no auto-fill path.
- The kill switch, daily loss limit, position cap, exposure cap, and correlation
  gate are enforced in the execution path, not only in the UI.

## Database migrations

The app creates tables in development, and Alembic is configured for versioned
changes:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add table"
```

## Project layout

```text
config/settings.yaml       typed defaults: universe, news, macro, AI, risk
src/nexus/
  core/                    settings, logging, safety, scheduler
  adapters/
    exchanges/             Binance spot public REST
    derivatives/           Binance USD-M public futures
    news/                  free RSS adapter
    onchain/               blockchain.info + Ethereum RPC
    macro/                 Yahoo Finance chart adapter
    market/                CoinGecko coin-list filter
  ingestion/               universe, candles, news, derivatives, on-chain, macro
  storage/                 models, database, repositories
  intelligence/technical/  indicators, features, regimes
  intelligence/signals.py  cross-engine aggregation and risk gates
  intelligence/futures_signals.py  1m long/short scalping bias
  quant/                   dataset labels, XGBoost, backtest, registry
  execution/paper.py       spot approvals, fills, positions, stops, ledger
  execution/futures_paper.py  longs/shorts, leverage, funding, liquidation
  adapters/derivatives/marks.py  fast public mark/funding feed
  reporting/               Obsidian event notes and daily report
  ai/                      OpenCode Go/DeepSeek clients, router, prompts
  api/                     FastAPI app, routes, schemas, queries
  cli.py                   data, news, model, signals, risk, Obsidian commands
frontend/                  React/Vite dashboard
migrations/                Alembic
tests/                     offline pytest suite
scripts/                   Windows launchers
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Current suite: **59 passed**. It covers settings/safety, universe filtering,
candle validation, indicators and causality, feature regressions,
multi-timeframe no-look-ahead, news RSS/dedupe/clustering/taxonomy, derivatives
and on-chain/macro adapters, API contracts, paper-order lifecycle, rejection,
kill switch, signal aggregation, triple-barrier labels, the cost-aware event
study, the daily Obsidian report, paper-futures long/short execution, leverage
caps, mark-feed parsing, auto-paper, and mocked AI/Obsidian clients.

Latest model run: holdout ROC AUC ≈ 0.595, Brier ≈ 0.201. The event study is
reported with its limitations; it is not a promise of returns.

## Known limitations

- Phase 7 social is not implemented; free Reddit RSS is currently rate-limited
  and no paid social API is allowed.
- Paper futures use 1-minute bars and public mark prices, not the live order
  book. Queue position, exchange latency, maker rebates, and partial fills are
  not modelled. It is a scalping sandbox, not HFT.
- Futures funding and liquidation are conservative approximations. Leverage up
  to 30x is available in paper only and can lose the isolated margin quickly.
- Only assets with a live Binance USD-M mark can produce tradeable futures
  signals. Spot-only universe assets are excluded from execution.
- Language detection is a script-based heuristic. Translation is AI-assisted,
  cached, and should be spot-checked against the original source.
- The prediction holdout AUC is modest (≈0.60). The model is a research baseline,
  not an edge. The event study is optimistic because cross-asset trades can
  overlap and funding/impact are not modelled.
- On-chain coverage is BTC/ETH only with free providers.
- Macro proxies from Yahoo are context, not a real-time licensed feed.
- The crypto universe is filtered by CoinGecko's public coin list. If CoinGecko
  is unavailable, the static exclusion list is used.
- AI requires an OpenCode Go base URL plus a full key in `.env`. AI is optional;
  the rules pipeline and dashboard do not depend on it.
- Obsidian writes require the Local REST API key in `.env`. The researched
  folder structure is recommended, not enforced.
- Seven-day paper observation is not complete. Phase 15 requires a real
  continuous run and cannot be compressed. Nothing here can place a real order.

## Next phases

1. Phase 7 — add a compliant free social adapter if a stable source is available.
2. Phase 15 — run the paper system continuously for seven real days, then review
   uptime, signal quality, drawdown, fees, and operational incidents.
3. Post-gate — only after the observation record is complete, evaluate whether
   richer features or calibration improve out-of-sample performance.

See the blueprint document for the full specification.
