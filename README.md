# NEXUS Crypto AI

Local-first crypto market intelligence, prediction research, paper-trading, and
portfolio-monitoring platform. Built from the NEXUS complete project blueprint
(`NEXUS_Crypto_AI_Complete_Project_Blueprint (1).docx`).

**Paper trading only. Live order placement is disabled in configuration and
enforced by the application. Nothing here is financial advice.**

## Current build: Phase 0–8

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
| 9 — AI router + Obsidian | AI router implemented; Obsidian client + event-note writer ready |
| 10–17 — Quant model, risk/strategy, paper execution, 7-day gate | Not yet |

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
.\.venv\Scripts\python.exe -m nexus.cli onchain
.\.venv\Scripts\python.exe -m nexus.cli derivatives
.\.venv\Scripts\python.exe -m nexus.cli macro
.\.venv\Scripts\python.exe -m nexus.cli obsidian-health
```

`obsidian-note --event-id <id>` writes one event into `02-News-Events/` in the
configured vault. The Local REST API plugin's self-signed HTTPS certificate is
accepted only on loopback (`verify_tls: false`); use the HTTP port 27123 if you
prefer not to disable certificate verification.

Or run the data bootstrap:

```powershell
scripts\bootstrap_data.bat
```

Current local dataset (at time of build):

- **44 active crypto assets** after CoinGecko tokenized-stock filtering
- **≈553,000 candles** across 1h/4h/1d
- **132 technical feature series**
- **114 news events** from 6 free feeds; 26 high-impact
- **42 futures-covered assets** with funding/OI/positioning
- **8 on-chain metrics** for BTC/ETH
- **3 macro series** (DXY, S&P 500, US 10Y)

Data lands in:

- `data/database/nexus.sqlite` — operational SQLite tables
- `data/parquet/candles/<SYMBOL>/<timeframe>.parquet` — full candle history
- `data/parquet/features/<SYMBOL>/<timeframe>.parquet` — engineered features
- `data/raw/` — timestamped provider snapshots and CoinGecko cache
- `data/processed/universe.json` and `feature_summary.json`

## Run the app

Backend:

```powershell
.\.venv\Scripts\python.exe -m uvicorn nexus.main:app --host 127.0.0.1 --port 8000
```

Dashboard, in a second terminal:

```powershell
cd frontend
cmd /c npm install
cmd /c npm run dev
```

Open:

- Dashboard: <http://127.0.0.1:5173>
- API docs: <http://127.0.0.1:8000/docs>
- Health: <http://127.0.0.1:8000/api/health>

Windows launchers:

```text
scripts\start_all.bat
scripts\start_backend.bat
scripts\start_frontend.bat
scripts\stop_all.bat
scripts\bootstrap_data.bat
scripts\refresh_data.bat
scripts\run_tests.bat
```

`scripts\start_all.bat` opens the API and dashboard in separate windows.

## Dashboard

The React dashboard is a clean, light-first workstation:

- **Overview** — virtual equity, paper P&L placeholders, market regime breadth,
  top technical scores, latest news, six-engine status, data health, events.
- **Markets** — searchable/filterable universe with price, 24h change, volume,
  spread, trend regime, volatility regime, technical score, bias.
- **Asset Detail** — price/EMA chart, 1h/4h/1d switch, RSI, MACD, ATR%, ADX,
  technical read, contradictions/invalidation notes, liquidity snapshot.
- **Intelligence** — engine cards plus live derivatives, news, on-chain, macro,
  and technical panels.
- **Newsroom** — free RSS timeline, filters, event detail with verified facts,
  AI interpretation, uncertainties, credibility, provenance.
- **System Health** — database coverage, freshness, providers, engines, warnings.

The remaining navigation entries are visible but explicitly disabled with their
target phase. No mock data is shown for them.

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
| `GET /api/intelligence/technical` | Regime counts, top/weak technical scores |
| `GET /api/intelligence/news` | News counts, latest events, engine status |
| `GET /api/intelligence/derivatives` | Funding, OI, long/short, taker ratio |
| `GET /api/intelligence/onchain` | BTC/ETH on-chain metrics |
| `GET /api/intelligence/macro` | DXY/SPX/US10Y proxies and risk regime |
| `GET /api/system/events` | Recent pipeline events |

All endpoints are read-only. There is no order endpoint.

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

## AI provider

The AI router supports **OpenCode Go** (primary) and direct DeepSeek (fallback).
`variant` is treated as a model variant; the configured model string is
`deepseek-v4.1-flash` with variant `max`.

Add to `.env` (never commit it):

```env
OPENCODE_GO_API_KEY=...
OPENCODE_GO_BASE_URL=...
```

The exact OpenCode Go base URL must be supplied by the account; the client
expects an OpenAI-compatible `/chat/completions` endpoint. If the base URL is
missing, AI analysis is disabled and the rule-based pipeline continues.
Daily call caps, JSON schema validation, prompt versions, model identifiers,
latency, token usage, and failure logs are persisted in SQLite.

## Safety model

- `trading.mode: paper`; `live_trading_enabled: false`; leverage disabled.
  Startup refuses any other configuration.
- No exchange trading credentials are used or stored.
- API/dashboard bind to `127.0.0.1`.
- `.env` is git-ignored; secrets are never returned by the API.
- Read-only intelligence endpoints only; no order execution exists in Phase 0–8.
- Manual approval is the design for future simulated entries (Phase 12).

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
  ai/                      OpenCode Go/DeepSeek clients, router, prompts
  api/                     FastAPI app, routes, schemas, queries
  cli.py                   init-db, refresh-universe, download, features,
                           news, derivatives, onchain, macro, health
frontend/                  React/Vite dashboard
migrations/                Alembic
tests/                     offline pytest suite
scripts/                   Windows launchers
```

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Current suite: **43 passed**. It covers settings/safety, universe filtering,
candle validation, indicators and causality, feature regressions,
multi-timeframe no-look-ahead, news RSS/dedupe/clustering/taxonomy, derivatives
and on-chain/macro adapters, API contracts (including news), and mocked
AI/Obsidian clients.

## Known limitations

- Phase 7 social is not implemented; free Reddit RSS is currently rate-limited
  and no paid social API is allowed.
- Phase 10–12 (quant prediction, risk/strategy, paper execution) are not built
  yet. The UI marks those routes as future phases.
- On-chain coverage is BTC/ETH only with free providers.
- Macro proxies from Yahoo are context, not a real-time licensed feed.
- The crypto universe is filtered by CoinGecko's public coin list. If CoinGecko
  is unavailable, the static exclusion list is used.
- AI requires an OpenCode Go base URL plus a full key in `.env`.
- Seven-day paper observation and live readiness are future phases. Nothing
  here can place a real order.

## Next phases

1. Phase 7 — compliant free social adapter with caching and rate-limit handling.
2. Phase 9 — Obsidian note templates and vault write path.
3. Phase 10 — triple-barrier labels, baseline/XGBoost, walk-forward, calibration.
4. Phase 11 — signal aggregation, no-trade state, risk gates, kill switch.
5. Phase 12 — paper execution, approvals, fills, fees/slippage, ledger.
6. Phase 13–15 — dashboard completion, QA, seven-day observation.

See the blueprint document for the full specification.
