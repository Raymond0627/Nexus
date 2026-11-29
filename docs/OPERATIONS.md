# NEXUS Crypto AI — Operations Runbook

**Mode:** paper only  
**Working directory:** `Opencode/nexus-crypto-ai`  
**API:** `http://127.0.0.1:8000`  
**Dashboard:** `http://127.0.0.1:5173`  
**Python:** 3.12 virtual environment at `.venv`

---

## 1. First-time setup

```powershell
cd "C:\Users\Lumeed\Desktop\Lumeed\Customer\IC\VS code\Opencode\nexus-crypto-ai"

uv venv --python 3.12 .venv
uv pip install --python .\.venv\Scripts\python.exe -e ".[dev]"
copy .env.example .env
```

Put only the keys you have in `.env`. Empty keys keep AI/Obsidian disabled; all public market data works without keys.

Initialize the database and load data:

```powershell
.\.venv\Scripts\python.exe -m nexus.cli init-db
.\.venv\Scripts\python.exe -m nexus.cli refresh-universe
.\.venv\Scripts\python.exe -m nexus.cli download --days 365 --timeframes 1h 4h 1d
.\.venv\Scripts\python.exe -m nexus.cli futures-data --days 30
.\.venv\Scripts\python.exe -m nexus.cli features
.\.venv\Scripts\python.exe -m nexus.cli news --no-ai
.\.venv\Scripts\python.exe -m nexus.cli onchain
.\.venv\Scripts\python.exe -m nexus.cli derivatives
.\.venv\Scripts\python.exe -m nexus.cli macro
```

For the bot timeframe dataset:

```powershell
.\.venv\Scripts\python.exe -m nexus.cli download --days 30 --timeframes 1m 5m 15m 30m --limit 44
```

Or use:

```powershell
scripts\bootstrap_data.bat
```

---

## 2. Start and stop

### Recommended local production-style run

```powershell
scripts\start_all.bat
```

or manually:

```powershell
# Terminal 1 — API
.\.venv\Scripts\python.exe -m uvicorn nexus.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — built dashboard
cd frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 5173
```

### Development dashboard

```powershell
scripts\start_all_dev.bat
```

### Stop

```powershell
scripts\stop_all.bat
```

The API and dashboard bind to loopback only. Do not expose them to a network.

---

## 3. Daily checks

### Health

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/observation/status
Invoke-RestMethod http://127.0.0.1:8000/api/streaming/status
```

Check:

- `status = ok`
- `scheduler_running = true`
- database present
- 1m candles fresh
- model/prediction status
- bot `last_scan_at` updating
- streaming `/api/streaming/status`: connected, stale symbols, latency, recorder rows
- no `api.err` tracebacks

### Dashboard

- `/health` — system health page
- `/futures` — manual futures terminal
- `/futures?tab=bots` — bot controls, timeframes, plans, open positions
- `/bots` — three-model comparison and holdout replay
- `/predictions` — 3-class long/short/neutral table

### Logs

```powershell
Get-Content logs\api.out -Tail 100
Get-Content logs\api.err -Tail 100
Get-Content logs\nexus.log -Tail 100
```

`logs/api.err` is the first place to look for scheduler or database errors.

---

## 4. Data refresh commands

| Task | Command |
|---|---|
| Universe | `python -m nexus.cli refresh-universe` |
| Spot snapshots | `python -m nexus.cli snapshots` |
| Historical candles | `python -m nexus.cli download --days 30 --timeframes 1m 5m 15m 30m --limit 44` |
| Futures watchlist candles | `python -m nexus.cli futures-data --days 30` |
| Features | `python -m nexus.cli features` |
| News (rules only) | `python -m nexus.cli news --no-ai` |
| News + AI batch | `python -m nexus.cli news-ai --limit 5` |
| Derivatives | `python -m nexus.cli derivatives` |
| On-chain | `python -m nexus.cli onchain` |
| Macro | `python -m nexus.cli macro` |
| Health | `python -m nexus.cli health` |
| Signals | `python -m nexus.cli signals --limit 12` |
| Risk | `python -m nexus.cli risk` |

The scheduler also refreshes snapshots, news, derivatives, on-chain, macro, candles, stops, and bot cycles while the API is running.

---

## 5. Models

### Legacy binary model

```powershell
.\.venv\Scripts\python.exe -m nexus.cli train --horizon 8 --threshold 0.55
```

### 3-class directional model

```powershell
.\.venv\Scripts\python.exe -m nexus.cli train-directional --horizon 15 --barrier 0.003
```

Outputs:

- `directional_model_runs`
- latest `directional_predictions`
- `artifacts/models/dir-<timestamp>.joblib`
- `artifacts/models/dir-<timestamp>-holdout.parquet`

### Bot holdout replay

```powershell
.\.venv\Scripts\python.exe -m nexus.cli backtest-bots
```

Writes `data/bot_backtest.json`, exposed at `/api/bots/backtest`.

The screening replay is **not** proof of future profit. Strategy thresholds were selected on the same holdout window; the live seven-day paper run is the real check.

---

## 6. Bot operations

### Start/stop

From the dashboard:

- **Bot Lab** → Start bot / Stop bot
- **Futures Paper → Bots** → Start bot / Stop bot

From the API:

```powershell
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/bots/momentum/start
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/bots/momentum/stop
```

Stopping blocks new entries. Existing positions remain protected by stop/TP/time-stop and can be closed manually.

### Change timeframe

```powershell
Invoke-RestMethod -Method Patch `
  -Uri http://127.0.0.1:8000/api/bots/momentum/config `
  -ContentType "application/json" `
  -Body '{"timeframe":"5m"}'
```

Allowed: `1s`, `1m`, `5m`, `15m`, `30m`, `1h`.

### What to watch

- `last_scan_at` should update.
- `last_signal_count` shows qualifying candidates.
- `best_technical` shows the closest technical score versus the required score for candle bots.
- `open_positions` shows entry, mark, stop, TP, and uPnL.
- `trades`, `win_rate`, `profit_factor`, `max_drawdown_pct`, `fees_paid`.

### 1s demo

The `1s` timeframe is a tick-momentum demo:

- `scalp_05` bracket: 0.5% take-profit / 0.3% stop
- 5-minute maximum hold
- 0.05% risk per trade
- max 3 positions
- one new position per second
- scans every second
- fee-aware EV gate enforced (TP/cost multiple + positive net edge)

It is expected to be noisy. The EV gate is designed to reject targets that cannot cover fees and slippage; if no high-quality tick setup passes, the bot correctly stays idle. Use it for observation, not as the primary edge.

### Maker-first execution

`bots.execution_mode` controls entry behavior:

- `taker` — immediate taker fills.
- `maker_post_only` — skip entries that do not cross the best bid/ask.
- `maker_then_taker` — try maker, fall back to taker.

`bots.maker_tp` lets take-profit exits use maker fees; stops and time stops remain taker. The paper fill model is a deterministic 1-second approximation, not an exchange queue simulator.

### Bot scheduler behavior

- Candle bots: every 15 seconds.
- 1s bots: every second.
- Active higher-timeframe candles refreshed every 120 seconds.
- `max_instances=1`; a slow cycle can skip the next tick. This is normal and visible in logs.

---

## 7. Manual futures operations

1. Open `/futures`.
2. Select symbol, side, margin, leverage.
3. Enter stop (required at 10x+) and optional take-profit.
4. Press **Queue long/short** and approve, or use the quick action.
5. Monitor in **Positions**.
6. Close manually or let the scheduler hit stop/TP/liquidation.

Risk limits are in `config/settings.yaml` under `futures`.

---

## 8. Kill switch

Activate:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/risk/kill-switch `
  -ContentType "application/json" `
  -Body '{"active":true}'
```

Or create the file:

```text
data/STOP_TRADING
```

Deactivate:

```powershell
Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/risk/kill-switch `
  -ContentType "application/json" `
  -Body '{"active":false}'
```

The kill switch blocks new entries. Existing positions remain managed; close them manually if required.

---

## 9. Phase 15 observation gate

The gate is a real-time seven-day paper observation. It cannot be compressed.

Marker:

```text
data/observation_start.json
```

Shape:

```json
{
  "started_at": "2026-11-28T12:18:53+00:00",
  "phase": "15",
  "mode": "paper",
  "commit": "496e1a2",
  "release": "3-class predictions page + per-bot timeframes"
}
```

Every runtime release resets the marker and the review reminder. Do not reset it to hide downtime.

Review at the end of the seven days:

- API/scheduler uptime
- 1m candle freshness
- account equity/drawdown
- bot trades/win rate/profit factor
- fees/funding
- liquidation events
- blocked decisions
- AI call logs
- `logs/api.err`
- whether the bots were actually started

If uptime was interrupted, restart the gate from the earliest valid time; do not shorten it.

---

## 10. Backup and restore

### Backup

Stop writes first (or checkpoint WAL):

```powershell
.\.venv\Scripts\python.exe -c "import sqlite3; from nexus.core.settings import get_settings; s=get_settings(); c=sqlite3.connect(s.resolve_path('data/database/nexus.sqlite')); c.execute('PRAGMA wal_checkpoint(TRUNCATE)'); c.close()"
```

Copy:

```text
data/database/nexus.sqlite
data/parquet/
data/bot_backtest.json
data/observation_start.json
artifacts/models/
config/settings.yaml
```

### Restore

1. Stop the API and dashboard.
2. Replace the files.
3. Start the API; `create_all()` ensures missing tables.
4. Verify `/api/health`.

Alembic migrations exist under `migrations/versions/`; `create_all()` handles the current schema for local use.

---

## 11. Troubleshooting

### API returns 500 after a schema change

Cause: SQLite table lacks a newly added column.

Fix:

```powershell
# Stop API, then:
.\.venv\Scripts\python.exe -m nexus.cli init-db
# or add the specific column with ALTER TABLE
```

Restart the API and check `/api/health`.

### Streaming shows disconnected or stale

Check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/streaming/status
Get-Content logs\api.err -Tail 100
```

- `futures_connected`/`spot_connected` show each websocket.
- `stale_symbols` lists symbols with no recent messages.
- The REST mark feed keeps the bots running if websockets drop.
- The recorder writes after `streaming.flush_seconds`; `buffered` can be non-zero until then.
- In this environment, futures `markPrice`/`aggTrade` streams have been unavailable; book/depth and spot `aggTrade` are recorded, with REST mark fallback.

### `database is locked`
Causes:

- a long write transaction,
- high-frequency 1s bot activity,
- an HTTP call made while holding a SQLite write transaction,
- external tooling holding the DB.

Fixes:

- Check `logs/api.err` for the exact job.
- Stop the 1s bot temporarily.
- Avoid running heavy CLI writes while the bot runner is active.
- Keep the 1s runner’s HTTP work outside the transaction (the order-book veto is skipped for 1s).
- Reduce bot cadence or switch 1s accounts to 1m.

### Bot says “Running” but no trades

Check:

1. `last_scan_at` updates.
2. `last_signal_count` is zero or nonzero.
3. `best_technical` versus `required` and `entry_threshold`.
4. The timeframe is appropriate.
5. The bot is not inside the daily-loss or margin cap.
6. The current market has a qualifying setup.

Selective bots can wait hours. The 1s demo trades frequently but is experimental.

### No short rows on AI Predictions

The page now uses `/api/intelligence/directional` and shows `All / Long / Short / Neutral`. If the table is still long-only, the browser is serving an old bundle or the API is on an old process. Rebuild the frontend and restart the preview/API.

### PowerShell blocks npm

Use:

```powershell
cmd /c "npm run dev"
```

### Port already in use

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen
Get-NetTCPConnection -LocalPort 5173 -State Listen
```

Stop the owning process, then restart.

### AI calls fail

- Check `.env` for the provider key/base URL.
- Check `ai_call_log` and `logs/api.err`.
- Verify the daily budget (`ai.max_event_calls`).
- The dashboard still works without AI; news rules and market data are independent.

### Obsidian fails

- Check the Local REST API plugin and `obsidian-health`.
- Use the HTTP port if the self-signed HTTPS certificate is rejected.
- Obsidian is optional and not on the trading path.

---

## 12. Safe shutdown checklist

1. Stop new bot entries (stop the bots).
2. Close or leave protective positions; the scheduler manages them while the API runs.
3. Activate the kill switch if you need a hard block.
4. Stop the dashboard.
5. Stop the API.
6. Check `logs/api.err` for final errors.
7. Back up SQLite/Parquet/artifacts if needed.

---

## 13. Verification commands

```powershell
# Backend
.\.venv\Scripts\python.exe -m ruff check src tests
.\.venv\Scripts\python.exe -m pytest

# Frontend
cd frontend
npm run build

# Runtime
Invoke-RestMethod http://127.0.0.1:8000/api/health
Invoke-RestMethod http://127.0.0.1:8000/api/bots
Invoke-RestMethod http://127.0.0.1:8000/api/intelligence/directional
```

Expected current baseline: Ruff clean, 62 tests pass, frontend build succeeds, health `ok`.

---

*End of operations runbook.*
