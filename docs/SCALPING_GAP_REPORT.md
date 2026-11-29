# NEXUS Crypto AI — Scalping Improvement Plan: Phase A Gap Report

**Source plan:** `docs/NEXUS Crypto AI Scalping Improvement Plan.docx`  
**Repository:** `Opencode/nexus-crypto-ai`  
**Mode:** paper only  
**Phase:** A — repository review and gap report; **no runtime code changed**  
**Baseline verified:** Ruff clean, **62 tests passed**, frontend production build passes

---

## 1. What was reviewed

- Repository source under `src/nexus/`, `frontend/src/`, `config/`, `tests/`.
- Existing architecture docs: `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/DATA_MODEL.md`, `docs/OPERATIONS.md`.
- Current scheduler jobs, bot strategy registry, paper/futures ledgers, API routes, and frontend futures chart.
- Current live paper state and bot configuration.

This report confirms real module names and identifies where the plan is already satisfied, partially satisfied, or missing.

---

## 2. Real module map for the plan

| Plan area | Actual module(s) / files | Current state |
|---|---|---|
| Settings / fees / leverage | `src/nexus/core/settings.py`, `config/settings.yaml` | Exists. `futures.maker_fee_pct` exists but is not used for fills. |
| Paper-mode safety | `src/nexus/core/safety.py`, `src/nexus/api/app.py` | Exists and enforced at startup. |
| Kill switch | `src/nexus/core/settings.py`, `src/nexus/intelligence/signals.py`, `src/nexus/execution/futures_paper.py`, `src/nexus/execution/bots.py` | Exists; file + API endpoint. |
| Scheduler | `src/nexus/core/scheduler.py` | Exists. Bot candle runner 15s; tick runner 1s. |
| Mark-price feed | `src/nexus/adapters/derivatives/marks.py` | Exists; REST `premiumIndex` every 1s; in-memory 300-point history. |
| Candle ingestion | `src/nexus/ingestion/candles.py`, `adapters/exchanges/binance.py` | Exists; REST download/refresh; Parquet + SQLite. |
| Technical features | `src/nexus/intelligence/technical/features.py`, `indicators.py`, `src/nexus/api/queries.py` | Exists; 30 model features + regimes/scoring. |
| News / AI | `src/nexus/ingestion/news.py`, `src/nexus/adapters/news/rss.py`, `src/nexus/ai/*` | Exists; rules + optional AI, translation, budgeted calls, Obsidian. |
| Derivatives | `src/nexus/ingestion/derivatives.py`, `adapters/derivatives/binance_futures.py` | Exists; funding/OI/ratio/taker ratio. |
| On-chain | `src/nexus/ingestion/onchain.py`, `adapters/onchain/*` | Exists; BTC/ETH only. |
| Macro | `src/nexus/ingestion/macro.py`, `adapters/macro/yahoo_finance.py` | Exists; DXY/SPX/US10Y proxies. |
| Legacy model | `src/nexus/quant/model.py`, `dataset.py`, `backtest.py` | Exists; triple-barrier binary XGBoost + walk-forward/calibration/event study. |
| 3-class model | `src/nexus/quant/model.py` (`train_directional`), `dataset.py` (`directional_labels`) | Exists; symmetric 3-class, one chronological 75/25 holdout. Not walk-forward. |
| Spot signals / risk | `src/nexus/intelligence/signals.py` | Exists. |
| Futures signals | `src/nexus/intelligence/futures_signals.py` | Exists; uses 3-class probabilities + technical/news/derivatives. |
| Manual spot paper | `src/nexus/execution/paper.py` | Exists; pending/fill/reject/stop lifecycle. |
| Manual futures paper | `src/nexus/execution/futures_paper.py` | Exists; leverage, fees, funding, liquidation, stop checks. |
| Bot engine | `src/nexus/execution/bots.py` | Exists; accounts, positions, decisions, snapshots, timeframes. |
| Bot strategies | `src/nexus/execution/strategies.py` | Exists; 3 models + shared parameters. |
| Bot holdout replay | `src/nexus/execution/bot_backtest.py` | Exists; single holdout replay, fees/slippage/funding, JSON output. |
| API | `src/nexus/api/routes.py`, `schemas.py`, `queries.py` | Exists; 50+ endpoints incl. bots, directional, futures, AI. |
| Futures chart | `frontend/src/components/FuturesChart.tsx`, `pages/FuturesPaper.tsx` | Exists; candles + live updates; **no trade markers or bracket lines**. |
| Bot Lab UI | `frontend/src/pages/BotLab.tsx`, `pages/FuturesPaper.tsx` | Exists; three-model comparison, backtest, timeframe/plan, Bots tab. |
| Predictions UI | `frontend/src/pages/Predictions.tsx` | Exists; long/short/neutral table + holdout metrics. |
| Observation gate | `src/nexus/core/observation.py`, `data/observation_start.json` | Exists; 7-day advisory gate. |

---

## 3. Gap matrix

### Workstream 1 — Fee-aware EV gate

| Requirement | Current state | Gap |
|---|---|---|
| Expected gross move from calibrated probabilities | 3-class probabilities exist but are not calibrated into target/stop probabilities. | Missing. |
| Cost model = entry + exit fee + slippage + expected funding | Fees/slippage are applied at fill time; no pre-trade EV calculation. | Missing. |
| `net_edge >= min_edge_multiple * cost` | No EV gate. | Missing. |
| `TP >= min_tp_cost_multiple * round_trip_cost` | No such rule. 1s TP is 0.15%, below fee+slippage breakeven. | Missing. |
| `ev_decisions` audit table | No table/log. | Missing. |
| Configurable fee schedule + stale warning | Maker/taker fields exist; taker is used for all fills; no stale-fee warning. | Partial. |

### Workstream 2 — Bracket order manager

| Requirement | Current state | Gap |
|---|---|---|
| Entry + SL + TP + time stop persisted as a bracket | `BotPosition` and `FuturesPosition` store stop, TP, and time stop on the position row. | Partial; no separate bracket/OCO entity. |
| Atomic open, reject if bracket cannot be registered | Bot and futures engines create position rows with stop/TP in one transaction; manual futures can omit stop/TP below 10x. | Partial. |
| OCO: cancel other exit when one fills | Exits are checked and closed by engine; no explicit cancel record because levels are fields, not orders. | Partial; no `BracketOrder`/OCO state. |
| Stop sizing presets (`scalp_05`, `scalp_03`, volatility) | Bot uses ATR-derived 2–3% stop, 1R TP; 1s uses 0.15% fixed. | Missing presets. |
| Break-even / trailing | Not implemented. | Missing. |
| Gap/slip model at stop | Fixed current-mark ± configured slippage. | Missing next-tick/gap model. |
| Liquidation guard | Manual futures rejects stop beyond liquidation; bots do not check stop vs liquidation distance. | Partial. |
| Health check: no position without exits | No health check; bot positions always have stop/TP, manual futures may not. | Missing. |
| Break-even win-rate display | Not shown. | Missing. |

### Workstream 3 — Websocket ingest + market recorder

| Requirement | Current state | Gap |
|---|---|---|
| Websocket streams (`markPrice@1s`, `bookTicker`, `aggTrade`, depth, kline) | REST polling every 1s. | Missing. |
| Reconnect/backoff/staleness watchdog | Mark feed catches exceptions and continues; no explicit watchdog/backoff/sequence-gap detection. | Partial/weak. |
| Tick/book/trade Parquet recorder | Only candle Parquet. | Missing. |
| In-memory queue + batched writes | Direct SQLite writes per bot cycle; HTTP calls removed for tick path. | Missing queue/batching. |
| Latency p50/p95/p99 | No exchange-vs-local latency metrics. | Missing. |
| Small liquid universe | 44 assets; `futures.symbols` can restrict but no dedicated scalp set. | Partial. |

### Workstream 4 — Microstructure features

| Requirement | Current state | Gap |
|---|---|---|
| Order-book imbalance / spread / depth slope | Live depth fetched on demand for a veto; not stored as features. | Missing feature store. |
| Trade-flow imbalance / intensity | Taker buy/sell ratio exists at derivative snapshot cadence, not 1s/5s/30s windows. | Partial. |
| Short-horizon volatility / realized spread | Not computed separately. | Missing. |
| Mark-vs-last basis, funding, OI change | Mark/index/funding exists; OI snapshot exists; no feature integration at scalp cadence. | Partial. |
| Liquidity filter | Spread filter exists; no depth-aware slippage filter. | Partial. |
| TP-before-SL net-of-cost labels | 3-class symmetric barrier labels, not preset-specific cost-aware labels. | Missing. |
| No look-ahead tests | Existing feature tests; no replay/live shared-path test for microstructure. | Missing for new features. |

### Workstream 5 — Maker-first execution

| Requirement | Current state | Gap |
|---|---|---|
| Entry modes taker/maker_post_only/maker_then_taker | All entries are taker at mark ± slippage. | Missing. |
| TP maker / stop market | Stop/TP are checked against mark and filled at mark ± slippage. | Missing order-type simulation. |
| Maker fill simulator + queue haircut | Not implemented. | Missing. |
| Fill rate / adverse selection / missed opportunity | Not logged. | Missing. |
| Taker-vs-maker replay comparison | Not implemented. | Missing. |

### Workstream 6 — Strategy rework

| Requirement | Current state | Gap |
|---|---|---|
| Keep three base models | Exists. | — |
| Add 1m/5m scalp variants with presets | Timeframes exist, but no preset-based scalp variants. | Missing. |
| Regime filter (dead/disorderly) | Technical volatility regime exists; not used as a scalp gate. | Partial. |
| Symbol selector top-K by volatility/liquidity/spread | All 44 assets scanned; no top-K selector. | Missing. |
| Long/short independent gates | Momentum/Sentiment long-only; Ensemble both. No per-side statistical gate. | Partial. |
| Session/hour analysis and blocks | Not implemented. | Missing. |
| Event-risk pause | High-impact news flag exists; not wired to entry pause. | Partial. |
| Walk-forward for each variant | One holdout replay. | Missing. |

### Workstream 7 — UI upgrades

| Requirement | Current state | Gap |
|---|---|---|
| Chart entry/exit markers | No markers. | Missing. |
| Bracket entry/stop/TP lines | No bracket lines. | Missing. |
| Trade card with fees/PnL/reason/EV | Decisions/positions exist in tables; no chart-linked card. | Partial. |
| Sortable/filterable trade log + CSV | Positions/decisions tables; no CSV. | Partial. |
| Bot telemetry panel | Basic metrics exist; no maker fill rate, EV rejects, latency, break-even win rate. | Partial. |
| Equity/drawdown per bot with fees | Equity curve exists; fees not separate on chart. | Partial. |
| Replay mode | Not implemented. | Missing. |
| WebSocket/SSE live UI | Polling. | Missing. |
| Always-visible paper/kill/data-health banner | Paper badge + checks exist; not a unified banner. | Partial. |

### Workstream 8 — Live readiness (disabled)

| Requirement | Current state | Gap |
|---|---|---|
| `LiveBroker` interface | No live broker. | Missing (intentional). |
| Exchange-side STOP_MARKET/TAKE_PROFIT_MARKET | Not implemented. | Missing. |
| Orphan-order reconciler | Not implemented. | Missing. |
| Interlocks (`ALLOW_LIVE`, file, report, keys) | Paper-only startup guard exists; no live gate. | Missing (intentional). |
| Testnet integration | Not implemented. | Missing. |

### Evaluation / go-live

| Requirement | Current state | Gap |
|---|---|---|
| Walk-forward protocol | Legacy binary model only. | Partial. |
| Untouched 2–3 week holdout | Single 5.2-day holdout. | Missing. |
| Cost sensitivity (2×) | Not automated. | Missing. |
| Parameter stability | Not automated. | Missing. |
| Bootstrap confidence intervals | Not implemented. | Missing. |
| Random-entry baseline | Not implemented. | Missing. |
| Regime/hour/long-short breakdown | Partial manual analysis only. | Partial. |
| Paper-vs-replay gap | Not tracked. | Missing. |
| Go-live report generator | Not implemented. | Missing. |

---

## 4. Conflicts and corrections to the plan

1. **Timeframes:** the plan says the existing Bot Lab has `1s`, `1m`, `5m`, `15m`. The repository also supports `30m` and `1h`. The implementation should keep all six unless the owner wants to restrict the set.
2. **1s mode:** the plan describes a 30-second max hold. The code uses `TICK_HOLD_SECONDS = 30`, `TICK_STOP_PCT = 0.0015`, and max 3 positions. Confirmed.
3. **1s loss:** the plan says the 1s scalper loses after fees. We observed this in live paper operation (negative after ~50 trades), but there is no committed automated report proving it. The gap report treats this as an operational observation, not a formal backtest result.
4. **Signal/exit labels:** the 3-class model predicts symmetric barrier first-touch, not “TP before SL for a specific preset net of costs.” Workstream 4’s label redesign is a real new model, not a tweak.
5. **Bracket semantics:** the code stores stop/TP on the position row and checks stop before TP in the same cycle. This is a conservative OCO-like behavior, but it is **not** a separate bracket order ledger with atomic cancel/register semantics.
6. **Manual futures:** stop is mandatory only at 10x+. The plan’s “100% of positions have a stop and TP at creation” is true for bot positions, but not for all manual futures positions. A health check is required before claiming 100%.
7. **Maker fees:** `futures.maker_fee_pct` exists in config but all current entries/exits use `taker_fee_pct`. Maker-first execution is new code, not a config flip.
8. **Order-book history:** the live order-book veto cannot be replayed. A market recorder is required before any order-book feature can be trusted in backtests.
9. **CORS:** the dashboard uses a same-origin Vite proxy, so the new `PATCH /bots/{key}/config` works in the bundled app. Direct cross-origin PATCH would need CORS method changes.
10. **Observation clock:** every runtime release resets the 7-day Phase 15 gate. Docs-only commits do not reset it. Phase B+ must be batched to minimize resets.

---

## 5. Exact test and verification commands

```powershell
cd "C:\Users\Lumeed\Desktop\Lumeed\Customer\IC\VS code\Opencode\nexus-crypto-ai"

# Backend lint + tests
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m pytest

# Frontend build
cd frontend
cmd /c "npm run build"
cd ..

# API smoke
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/bots
Invoke-RestMethod http://127.0.0.1:8000/api/intelligence/directional
Invoke-RestMethod "http://127.0.0.1:8000/api/futures/ticks?symbol=BTC/USDT&limit=300"

# Bot replay
.\.venv\Scripts\python.exe -m nexus.cli backtest-bots

# Data refresh for higher bot timeframes
.\.venv\Scripts\python.exe -m nexus.cli download --days 30 --timeframes 1m 5m 15m 30m --limit 44
```

Current baseline: **Ruff clean, 62 tests passed, frontend build passes**. Any Phase B change must keep these green and add new unit tests.

---

## 6. Proposed implementation order and release batching

The plan’s Phase B starts with EV gate + bracket manager. To minimize Phase 15 resets, batch each runtime release:

### Release 1 — Phase B: EV gate + bracket manager
- New `nexus/execution/ev_gate.py`
- New `ev_decisions` table + migration
- New bracket/preset logic (initially fields on existing position rows + explicit bracket state)
- Stop/TP presets, liquidation guard, break-even/trailing, gap/slip model
- Health check for unprotected positions
- Unit tests for cost math, OCO race, slip, liquidation guard, atomic open
- **One observation reset**

### Release 2 — Phase C: websocket ingest + market recorder
- Async ingest service and reconnect/watchdog
- Tick/book/trade Parquet recorder
- Latency metrics + health endpoint
- **One observation reset**

### Release 3 — Phase D: UI markers, brackets, trade log, telemetry
- Chart markers, bracket lines, trade cards, CSV, telemetry, break-even win rate
- **One observation reset**

### Release 4 — Phase E: microstructure + maker-first
- Order-book/trade-flow features, shared replay/live path
- Maker fill simulator, maker-first mode, taker-vs-maker report
- **One observation reset**

### Release 5 — Phase F: scalp variants + evaluation
- Scalp presets, regime/symbol filters, session analysis, event pause
- Walk-forward, cost sensitivity, random baseline, bootstrap CIs
- **One observation reset**

### Phase G — continuous paper run
- Freeze configuration, run 4–8+ weeks, generate go-live report
- No code changes during the frozen run

### Phase H — live readiness (disabled)
- `LiveBroker` interface, reconciler, interlocks, testnet tests
- No live orders; owner approval required

**Total: 5 runtime resets** if batched as above, versus many resets if each small change ships separately.

---

## 7. Safety confirmation

Phase A made **no runtime code changes**. The following remain intact:

- `assert_paper_mode()` startup guard
- loopback-only API binding
- kill-switch file and API
- no live exchange order endpoints
- no live API keys required
- paper-only spot/futures/bot ledgers
- existing 7-day observation marker (runtime release `496e1a2`)

No live-trading code will be added in Phases B–G. Phase H is a disabled interface only, with explicit interlocks and owner approval.

---

## 8. Recommended decision

Proceed with **Release 1 (Phase B: EV gate + bracket manager)** next.

It has the highest impact on the owner’s actual goal:

- stops the 1s scalper from taking fee-negative trades,
- makes every bot entry cost-aware,
- guarantees stop/TP at position creation,
- adds the audit trail needed for every later workstream,
- creates the bracket semantics that the UI markers and maker execution will use.

**Awaiting owner approval to begin Release 1.**
