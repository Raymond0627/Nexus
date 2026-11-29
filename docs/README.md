# NEXUS Crypto AI — Documentation

This directory contains the architecture, API, data-model, and operations documentation for the local-first NEXUS Crypto AI platform.

> **Paper trading only.** Live order placement is disabled by configuration and enforced at process startup. Nothing here is financial advice.

## Documentation map

| Document | What it covers |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | End-to-end system architecture, runtime topology, data flows, intelligence engines, paper execution, Bot Lab, frontend, scheduler, safety, and limitations. |
| [API.md](API.md) | HTTP API surface, conventions, endpoint catalog, request examples, and polling guidance. |
| [DATA_MODEL.md](DATA_MODEL.md) | SQLite entities and relationships, Parquet layout, model artifacts, retention, and data-quality rules. |
| [OPERATIONS.md](OPERATIONS.md) | Setup, runbooks, health checks, observation gate, backup, and troubleshooting. |
| [SCALPING_GAP_REPORT.md](SCALPING_GAP_REPORT.md) | Phase A gap report for the Scalping Improvement Plan. |

## System at a glance

```text
Binance / CoinGecko / RSS / Yahoo / on-chain
                    │
                    ▼
        Ingestion + normalisation
   (candles, snapshots, news, derivatives,
      on-chain, macro, universe)
                    │
        ┌───────────┴───────────┐
        ▼                       ▼
   SQLite (WAL)            Parquet files
   operational state       candle history
        │
        ▼
 Technical features → news/AI → derivatives → macro → 3-class model
        │
        ▼
 Signal + risk engine
        │
        ├── Manual spot paper account
        ├── Manual perpetual-futures paper account
        └── Three autonomous Bot Lab accounts
                    │
                    ▼
        FastAPI JSON API + scheduler
                    │
                    ▼
        React / Vite dashboard
```

## Release snapshot

| Item | Value |
|---|---|
| Application | NEXUS Crypto AI |
| Mode | Paper only |
| Backend | Python 3.12, FastAPI, SQLAlchemy, SQLite |
| Frontend | React 18, Vite, TypeScript, Recharts, lightweight-charts |
| Assets | 44 active crypto assets |
| Candle history | 30 days of 1m, 5m, 15m, 30m, 1h plus longer 4h/1d history |
| Prediction models | Legacy binary triple-barrier baseline + symmetric 3-class long/short/neutral model |
| Bot accounts | Momentum Rules, Event & Sentiment, Ensemble ML |
| Bot timeframes | `1s`, `1m`, `5m`, `15m`, `30m`, `1h` |
| Streaming | Binance USD-M book/depth + spot trade-flow websockets, 1s Parquet snapshots |
| Observation gate | Seven continuous paper days, Phase 15 |
