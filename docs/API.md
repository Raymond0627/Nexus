# NEXUS Crypto AI — HTTP API

**Base URL:** `http://127.0.0.1:8000/api`  
**OpenAPI:** `http://127.0.0.1:8000/docs`  
**Auth:** none; the API is loopback-only and intended for the local dashboard.  
**Content type:** `application/json`

The dashboard calls the API through the Vite same-origin proxy (`/api` → `127.0.0.1:8000`). Direct cross-origin calls are limited by CORS to the configured local dashboard origins.

---

## 1. Conventions

### Success and errors

Successful responses use the endpoint's Pydantic schema. Errors use FastAPI's standard shape:

```json
{ "detail": "Human-readable reason" }
```

Common status codes:

| Code | Meaning |
|---:|---|
| 200 | Success |
| 400 | Invalid configuration / unsupported timeframe |
| 404 | Unknown asset, event, bot, order, or position |
| 409 | Risk gate or execution conflict (often returned as 400 by the paper engine) |
| 422 | Request validation failure |
| 500 | Unhandled server error; inspect `logs/api.err` |

### Caching

- `GET /api/markets` and futures market scans use in-process caches (120s spot, 25s futures).
- `/api/health` uses a 30s cache.
- The frontend has a GET cache with a default 30s TTL; mutations clear it.
- Polling frequencies are chosen by the page, not by the API.

### Time

All timestamps are UTC ISO-8601 strings unless the endpoint explicitly returns a display label.

---

## 2. Endpoint catalog

### 2.1 Meta, health, events

| Method | Path | Purpose |
|---|---|---|
| GET | `/meta` | App name, mode, version, paper status |
| GET | `/health` | API, scheduler, database, data freshness, engine status |
| GET | `/system/events?limit=50` | Recent `system_events` |
| GET | `/observation/status` | Phase 15 start/remaining days/commit |
| GET | `/streaming/status` | Websocket connection, staleness, latency, recorder health |

### 2.2 Markets and assets

| Method | Path | Purpose |
|---|---|---|
| GET | `/markets` | 44-asset spot market table with technical summaries |
| GET | `/assets/detail?symbol=BTC/USDT` | Asset detail, indicators, prediction, news |
| GET | `/assets/candles?symbol=BTC/USDT&timeframe=1m&limit=300` | OHLCV chart points with indicators |

Supported chart timeframes: `1m`, `5m`, `15m`, `30m`, `1h`, `4h`, `1d`. The 1s view is served by `/futures/ticks`.

### 2.3 Intelligence

| Method | Path | Purpose |
|---|---|---|
| GET | `/intelligence/technical` | Top/weak technical opportunities |
| GET | `/intelligence/news` | News intelligence summary and asset mapping |
| GET | `/intelligence/derivatives` | Funding/OI/positioning table |
| GET | `/intelligence/onchain` | BTC/ETH on-chain metrics |
| GET | `/intelligence/macro` | DXY/SPX/US10Y macro proxies |
| GET | `/intelligence/predictions` | Legacy binary long-only prediction model |
| GET | `/intelligence/directional` | 3-class long/short/neutral predictions |
| GET | `/intelligence/signals` | Aggregated spot signals and risk state |

#### `GET /intelligence/directional`

Returns the latest 3-class model and one row per active asset.

```json
{
  "as_of": "2026-11-28T12:18:00+00:00",
  "model": {
    "version": "dir-20261128_083014",
    "dataset_version": "directional-1m-15c-1310366",
    "horizon_candles": 15,
    "barrier_pct": 0.003,
    "train_rows": 982774,
    "test_rows": 327592,
    "metrics": {
      "accuracy": 0.5102,
      "log_loss": 0.8983,
      "precision": { "short": 0.423, "neutral": 0.661, "long": 0.409 },
      "recall": { "short": 0.427, "neutral": 0.730, "long": 0.360 }
    },
    "created_at": "2026-11-28T08:30:14+00:00"
  },
  "count": 44,
  "rows": [
    {
      "asset": "NIGHT",
      "p_long": 0.385,
      "p_short": 0.519,
      "p_neutral": 0.097,
      "direction": "short",
      "confidence": 0.519,
      "feature_timestamp": "2026-11-28T08:11:00+00:00",
      "predicted_at": "2026-11-28T08:30:14+00:00"
    }
  ]
}
```

Direction is the argmax class with a 0.40 floor in the training/prediction writer; low confidence does not imply profitability.

### 2.4 News

| Method | Path | Purpose |
|---|---|---|
| GET | `/news?limit=50&category=&asset=` | Paginated news list |
| GET | `/news/{event_id}` | Full event detail incl. translation/analysis |
| POST | `/news/{event_id}/translate` | Translate non-English event to English |
| POST | `/news/{event_id}/analyze` | On-demand AI interpretation |

`translate` and `analyze` require a configured AI provider. Results are persisted in the event and logged in `ai_call_log`.

### 2.5 Risk and kill switch

| Method | Path | Purpose |
|---|---|---|
| GET | `/risk/status` | Spot paper risk state |
| GET | `/risk/kill-switch` | Kill-switch state and file path |
| POST | `/risk/kill-switch` | Set kill switch on/off |

Request:

```json
{ "active": true }
```

While active, new paper and futures orders are rejected.

### 2.6 Spot paper

| Method | Path | Purpose |
|---|---|---|
| GET | `/paper/account` | Balance, positions, orders, equity curve |
| POST | `/paper/orders` | Queue a spot paper order |
| POST | `/paper/orders/{order_id}/approve` | Approve and fill |
| POST | `/paper/orders/{order_id}/reject?reason=...` | Reject |
| POST | `/paper/positions/{position_id}/close` | Close a spot position |
| POST | `/paper/orders/from-signal` | Create an order from the current signal table |
| POST | `/paper/check-stops` | Run stop checks immediately |

Spot order request:

```json
{
  "symbol": "BTC/USDT",
  "stake": 250.0,
  "stop_price": 58000.0
}
```

### 2.7 Manual futures

| Method | Path | Purpose |
|---|---|---|
| GET | `/futures/market` | Quotes, funding, mark/index, account summary |
| GET | `/futures/account` | Balance, positions, orders, equity curve |
| GET | `/futures/risk` | Futures risk checks and limits |
| GET | `/futures/signals?limit=10` | Long/short watchlist signals with 3-class probabilities |
| GET | `/futures/orderbook?symbol=BTC/USDT&limit=10` | Live Binance depth |
| GET | `/futures/ticks?symbol=BTC/USDT&limit=300` | 1s chart points (spot seed + live marks) |
| POST | `/futures/orders` | Queue a futures order |
| POST | `/futures/orders/quick` | Immediate fill within risk gates |
| POST | `/futures/orders/{order_id}/approve` | Approve a queued order |
| POST | `/futures/orders/{order_id}/reject?reason=...` | Reject |
| POST | `/futures/positions/{position_id}/close` | Close a position |
| POST | `/futures/check-stops` | Run stop/TP/liquidation checks immediately |

Futures order request:

```json
{
  "symbol": "BTC/USDT",
  "side": "long",
  "margin": 250.0,
  "leverage": 3.0,
  "stop_price": 58000.0,
  "take_profit_price": 64000.0
}
```

Rules:

- `side`: `long` or `short`.
- `leverage`: 1–30.
- Stop required at 10x+.
- Max open manual positions: 2.
- One position per asset.
- Market fills use mark ± slippage.
- Taker fee on entry/exit; funding every 8 hours; liquidation is simulated.

### 2.8 Bots

| Method | Path | Purpose |
|---|---|---|
| GET | `/bots` | All bot accounts with metrics, plan, open positions, decisions, equity curve |
| GET | `/bots/backtest` | Latest holdout replay |
| GET | `/bots/trades?symbol=&key=&limit=` | Closed bot trades for chart markers/trade log |
| GET | `/bots/{key}` | One bot detail |
| GET | `/bots/{key}/signals?limit=3` | Current qualifying signals with ticket-ready sizing |
| PATCH | `/bots/{key}/config` | Change bot timeframe |
| POST | `/bots/{key}/start` | Enable the bot |
| POST | `/bots/{key}/stop` | Disable new entries (positions remain managed) |

`key` is one of `momentum`, `sentiment`, `ensemble`.

#### Bot summary

```json
{
  "key": "momentum",
  "name": "Momentum Rules",
  "strategy": "momentum",
  "model_version": null,
  "enabled": true,
  "timeframe": "1s",
  "plan": {
    "entry": "1s tick momentum: enter with the last 5–12 mark move (≥0.02%).",
    "stop": "0.15% fixed stop",
    "take_profit": "1R (0.15%)",
    "max_hold": "30 seconds",
    "scan": "every 1 second",
    "risk_pct": 0.05,
    "leverage": 3.0
  },
  "last_scan_at": "2026-11-28T12:18:00+00:00",
  "last_signal_count": 378,
  "best_technical": null,
  "required_probability_long": 0.0,
  "starting_balance": 10000.0,
  "equity": 10031.2,
  "net_profit": 31.2,
  "win_rate": 48.0,
  "profit_factor": 1.12,
  "trades": 18,
  "open_positions": [],
  "decisions": [],
  "equity_curve": []
}
```

#### Change timeframe

```http
PATCH /api/bots/momentum/config
```

```json
{ "timeframe": "5m" }
```

Allowed: `1s`, `1m`, `5m`, `15m`, `30m`, `1h`.

#### Bot signals

`GET /bots/{key}/signals?limit=3` returns ticket-ready rows:

```json
{
  "bot": "ensemble",
  "name": "Ensemble ML",
  "count": 1,
  "signals": [
    {
      "symbol": "ZRO/USDT",
      "base": "ZRO",
      "side": "long",
      "score": 0.42,
      "confidence": 0.42,
      "price": 1.23,
      "margin": 416.67,
      "leverage": 3.0,
      "notional": 1250.0,
      "stop_price": 1.2,
      "take_profit_price": 1.26,
      "stop_distance_pct": 2.0,
      "technical_score": 0.74,
      "news_score": 0.0,
      "ai_news_score": 0.0,
      "onchain_score": 0.0,
      "derivatives_score": 0.0,
      "macro_score": 0.0,
      "breadth_score": 0.1,
      "reasons": ["technical +0.74"]
    }
  ]
}
```

The Bots tab uses this to populate the manual futures ticket via **Use top signal**. The signal is not auto-queued; the user reviews it.

### 2.9 Research and model lab

| Method | Path | Purpose |
|---|---|---|
| GET | `/research/preview` | Latest daily/research note preview |
| GET | `/intelligence/predictions` | Legacy model run and latest predictions |
| GET | `/intelligence/directional` | 3-class model run and latest predictions |

---

### 2.10 Streaming status

`GET /api/streaming/status`

```json
{
  "enabled": true,
  "running": true,
  "connected": true,
  "futures_connected": true,
  "spot_connected": true,
  "messages": 55400,
  "snapshots": 70,
  "stale_symbols": [],
  "latency_ms": { "p50": 557.5, "p95": 580.1, "p99": 610.4, "samples": 2000 },
  "recorder": {
    "rows": 365,
    "buffered": 65,
    "files": 5,
    "bytes": 80301,
    "root": ".../data/parquet/streams/1s"
  }
}
```

The response reports both futures and spot websocket connections. The local environment receives futures book/depth and spot `aggTrade`; futures mark/trade streams may be unavailable, so mark/index/funding use the REST feed fallback.

---

## 3. Polling guidance
The built-in dashboard uses these intervals. External clients should respect them or use the documented TTLs.

| Data | Interval |
|---|---:|
| Futures account / market / order book | 1s |
| 1s ticks | 1s |
| 1m candles | 10s |
| Manual futures signals | 6s |
| Bot summaries | 5s |
| Bot backtest | 60s |
| Predictions | 30s |
| Health | 15–30s |
| Spot market rows | 30–120s |

Avoid polling expensive endpoints (`/futures/signals`, `/intelligence/directional`, `/bots/backtest`) faster than their underlying caches.

---

## 4. Example client flow: start a bot and use its signal

```text
1. GET  /api/bots
   → confirm the bot is stopped and review its plan/timeframe
2. PATCH /api/bots/momentum/config  { "timeframe": "1s" }
   → optional; choose the trading horizon
3. POST /api/bots/momentum/start
   → bot evaluates on its next cycle
4. GET  /api/bots/momentum/signals?limit=1
   → current qualifying signal, if any
5. POST /api/futures/orders
   → queue the signal into the manual account after review
6. POST /api/bots/momentum/stop
   → stop new entries; open positions remain stop/TP managed
```

---

## 5. Example client flow: manual futures trade

```text
1. GET  /api/futures/market              → choose symbol, mark, funding
2. GET  /api/futures/risk                → confirm checks are green
3. POST /api/futures/orders              → queue order
4. POST /api/futures/orders/{id}/approve → fill
5. GET  /api/futures/account             → monitor position
6. POST /api/futures/positions/{id}/close
```

---

## 6. Notes and limitations

- There is no authentication because the API binds to loopback. Do not expose it to a network.
- The API is not a public multi-tenant service.
- AI endpoints require a configured provider and respect the daily call budget.
- The 1s tick endpoint is synthetic and should not be treated as exchange-native 1s futures data.
- The 3-class model is a research input; the API does not promise profitability.
- Direct cross-origin `PATCH` calls need CORS method configuration; the bundled dashboard uses the same-origin proxy.

---

*End of API document.*
