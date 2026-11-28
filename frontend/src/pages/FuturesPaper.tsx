import { useMemo, useState } from "react";
import { sendJson } from "../api";
import { useApi } from "../hooks/useApi";
import type {
  CandlePoint,
  CandlesResponse,
  FuturesAccount,
  FuturesActionResponse,
  FuturesMarketResponse,
  FuturesRiskResponse,
  FuturesSignalRow,
  FuturesSignalsResponse,
} from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge, toneForBias } from "../components/StatusBadge";
import {
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
  titleCase,
} from "../format";

function money(value: number): string {
  return `$${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function liquidationPrice(
  side: string,
  entry: number,
  leverage: number,
  maintenancePct: number,
): number {
  if (side === "long") return entry * (1 - 1 / leverage + maintenancePct / 100);
  return entry * (1 + 1 / leverage - maintenancePct / 100);
}

function MiniChart({ points }: { points: CandlePoint[] }) {
  if (points.length < 2) {
    return (
      <div className="empty-state">
        No 1m candles yet. Run the futures-data download to populate the fast chart.
      </div>
    );
  }
  const width = 760;
  const height = 180;
  const padding = 10;
  const closes = points.map((point) => point.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || Math.max(0.0001, max * 0.001);
  const path = points
    .map((point, index) => {
      const x = padding + (index / (points.length - 1)) * (width - padding * 2);
      const y = height - padding - ((point.close - min) / span) * (height - padding * 2);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  return (
    <div className="equity-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="1 minute price chart">
        <polyline points={path} fill="none" stroke="var(--accent)" strokeWidth="2" />
      </svg>
      <div className="equity-meta">
        <span>Low {formatPrice(min)}</span>
        <span>High {formatPrice(max)}</span>
        <span>Last {formatPrice(closes[closes.length - 1])}</span>
      </div>
    </div>
  );
}

export function FuturesPaper() {
  const account = useApi<FuturesAccount>("/api/futures/account", undefined, {
    ttlMs: 1000,
    refreshMs: 2000,
  });
  const market = useApi<FuturesMarketResponse>("/api/futures/market", undefined, {
    ttlMs: 1500,
    refreshMs: 2000,
  });
  const signals = useApi<FuturesSignalsResponse>("/api/futures/signals", undefined, {
    ttlMs: 3000,
    refreshMs: 6000,
  });
  const risk = useApi<FuturesRiskResponse>("/api/futures/risk", undefined, {
    ttlMs: 2000,
    refreshMs: 4000,
  });
  const [symbol, setSymbol] = useState("BTC/USDT");
  const [side, setSide] = useState<"long" | "short">("long");
  const [margin, setMargin] = useState("250");
  const [leverage, setLeverage] = useState("3");
  const [stop, setStop] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [autoPaper, setAutoPaper] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const candles = useApi<CandlesResponse>(
    "/api/assets/candles",
    { symbol, timeframe: "1m", limit: 120 },
    { ttlMs: 5000, refreshMs: 10000 },
  );

  const quote = market.data?.quotes.find((item) => item.symbol === symbol);
  const mark = quote?.mark_price ?? 0;
  const leverageNumber = Number(leverage) || 1;
  const marginNumber = Number(margin) || 0;
  const maintenance = Number(risk.data?.limits.maintenance_margin_pct ?? 0.5);
  const estimatedLiquidation = mark > 0
    ? liquidationPrice(side, mark, leverageNumber, maintenance)
    : 0;
  const estimatedNotional = marginNumber * leverageNumber;
  const estimatedQuantity = mark > 0 ? estimatedNotional / mark : 0;
  const requiresStop = leverageNumber >= 10 && !stop;
  const pending = account.data?.orders.filter((order) => order.status === "pending") ?? [];
  const recent = account.data?.orders.filter((order) => order.status !== "pending").slice(0, 10) ?? [];
  const checks = risk.data?.checks ?? [];
  const blocked = checks.filter((check) => check.status === "blocked");
  const tradeableSignals = signals.data?.rows.filter((row) => row.tradeable) ?? [];

  const selectedCheck = useMemo(
    () => checks.find((check) => check.key === "kill_switch"),
    [checks],
  );

  async function refreshAll() {
    await Promise.all([account.reload(), market.reload(), signals.reload(), risk.reload()]);
  }

  async function act(key: string, action: () => Promise<FuturesActionResponse>) {
    setBusy(key);
    setNotice(null);
    setActionError(null);
    try {
      const result = await action();
      setNotice(result.message);
      await refreshAll();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Futures action failed");
    } finally {
      setBusy(null);
    }
  }

  async function submit(quick: boolean) {
    const body = {
      symbol,
      side,
      margin: marginNumber,
      leverage: leverageNumber,
      stop_price: stop ? Number(stop) : null,
      take_profit_price: takeProfit ? Number(takeProfit) : null,
    };
    await act(quick ? "quick" : "queue", () =>
      sendJson<FuturesActionResponse>(
        quick ? "/api/futures/orders/quick" : "/api/futures/orders",
        "POST",
        body,
      ),
    );
  }

  function loadSignal(row: FuturesSignalRow) {
    setSymbol(row.symbol);
    setSide(row.side === "short" ? "short" : "long");
    setMargin(String(Math.max(10, Math.round(row.margin))));
    setLeverage(String(row.leverage));
    setStop(row.stop_price.toFixed(6));
    setTakeProfit(row.take_profit_price.toFixed(6));
    setNotice(`Loaded ${row.side} ${row.symbol} into the ticket`);
  }

  async function queueSignal(row: FuturesSignalRow) {
    await act(`signal-${row.symbol}`, () =>
      sendJson<FuturesActionResponse>("/api/futures/orders", "POST", {
        symbol: row.symbol,
        side: row.side,
        margin: row.margin,
        leverage: row.leverage,
        stop_price: row.stop_price,
        take_profit_price: row.take_profit_price,
      }),
    );
  }

  if (account.loading && !account.data) {
    return <div className="page-state">Loading the paper futures account…</div>;
  }
  if (account.error || !account.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the paper futures account.</strong>
        <span>{account.error ?? "Unknown API error"}</span>
        <button onClick={() => void refreshAll()}>Retry</button>
      </div>
    );
  }

  const state = account.data;

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PAPER FUTURES · LONG / SHORT</div>
          <h1>Fast paper perpetuals</h1>
          <p className="muted">
            Simulated perpetual futures with leverage, shorts, mark-price fills, funding, and
            liquidation. Paper only; no live order path exists.
          </p>
        </div>
        <div className="heading-actions">
          <StatusBadge
            label={selectedCheck?.status === "blocked" ? "Kill switch active" : "Paper only"}
            tone={selectedCheck?.status === "blocked" ? "red" : "teal"}
            dot
          />
          <button className="button secondary" onClick={() => void refreshAll()}>
            Refresh
          </button>
        </div>
      </div>

      {notice ? <div className="notice success">{notice}</div> : null}
      {actionError ? <div className="notice error">{actionError}</div> : null}
      {blocked.length ? (
        <div className="notice error">
          <strong>{blocked.length} futures gate(s) blocked.</strong>{" "}
          {blocked.map((check) => check.detail).join(" · ")}
        </div>
      ) : null}

      <div className="stat-grid">
        <StatCard label="Futures equity" value={money(state.equity)} hint={`Cash ${money(state.cash)}`} />
        <StatCard
          label="Available margin"
          value={money(state.available_margin)}
          hint={`${money(state.margin_used)} locked`}
        />
        <StatCard
          label="Unrealized P&L"
          value={money(state.unrealized_pnl)}
          hint={`Fees ${money(state.fees_paid)} · funding ${money(state.funding_paid)}`}
          tone={state.unrealized_pnl >= 0 ? "positive" : "negative"}
        />
        <StatCard
          label="Today's P&L"
          value={formatPercent(state.today_pnl_pct)}
          hint={`Daily stop -${state.daily_loss_limit_pct.toFixed(2)}%`}
          tone={state.today_pnl_pct >= 0 ? "positive" : "negative"}
        />
      </div>

      <div className="check-strip">
        {checks.map((check) => (
          <StatusBadge
            key={check.key}
            label={`${check.label}: ${check.status}`}
            tone={
              check.status === "ok" ? "green" : check.status === "warn" ? "amber" : "red"
            }
            dot
          />
        ))}
      </div>

      <div className="two-column wide-left">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">TICKET</div>
              <h2>{symbol} · {side === "long" ? "Long" : "Short"}</h2>
            </div>
            <span className="muted">
              {quote ? `Mark ${formatPrice(quote.mark_price)}` : "No mark"}
              {quote ? ` · funding ${formatPercent(quote.funding_rate * 100, 4)}` : ""}
            </span>
          </div>

          <div className="futures-ticket-grid">
            <label className="field">
              <span>Symbol</span>
              <select
                className="select-input"
                value={symbol}
                onChange={(event) => setSymbol(event.target.value)}
              >
                {(market.data?.quotes ?? []).map((item) => (
                  <option key={item.symbol} value={item.symbol}>{item.symbol}</option>
                ))}
              </select>
            </label>
            <div className="field">
              <span>Side</span>
              <div className="side-toggle">
                <button
                  className={`button ${side === "long" ? "side-long active" : "side-long"}`}
                  onClick={() => setSide("long")}
                >
                  Long
                </button>
                <button
                  className={`button ${side === "short" ? "side-short active" : "side-short"}`}
                  onClick={() => setSide("short")}
                >
                  Short
                </button>
              </div>
            </div>
            <label className="field">
              <span>Margin (USDT)</span>
              <input
                className="ticket-input"
                type="number"
                min="10"
                step="10"
                value={margin}
                onChange={(event) => setMargin(event.target.value)}
              />
            </label>
            <label className="field">
              <span>Leverage</span>
              <select
                className="select-input"
                value={leverage}
                onChange={(event) => setLeverage(event.target.value)}
              >
                {Array.from({ length: Math.floor(state.max_leverage) }, (_, index) => index + 1).map(
                  (value) => (
                    <option key={value} value={value}>{value}x</option>
                  ),
                )}
              </select>
            </label>
            <label className="field">
              <span>Stop price (optional)</span>
              <input
                className="ticket-input"
                type="number"
                step="any"
                placeholder="auto-managed by you"
                value={stop}
                onChange={(event) => setStop(event.target.value)}
              />
            </label>
            <label className="field">
              <span>Take profit (optional)</span>
              <input
                className="ticket-input"
                type="number"
                step="any"
                placeholder="price"
                value={takeProfit}
                onChange={(event) => setTakeProfit(event.target.value)}
              />
            </label>
          </div>

          <div className="estimate-box">
            <div><span>Notional</span><strong>{money(estimatedNotional)}</strong></div>
            <div><span>Quantity</span><strong>{estimatedQuantity.toFixed(6)}</strong></div>
            <div><span>Est. liquidation</span><strong>{estimatedLiquidation ? formatPrice(estimatedLiquidation) : "—"}</strong></div>
            <div><span>Taker fee</span><strong>{money(estimatedNotional * state.taker_fee_pct / 100)}</strong></div>
          </div>

          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={autoPaper}
              onChange={(event) => setAutoPaper(event.target.checked)}
            />
            <span>Auto-paper: fill immediately without a second approval</span>
          </label>

          <div className="button-row">
            <button
              className="button approve"
              disabled={busy !== null || !quote || requiresStop}
              onClick={() => void submit(autoPaper)}
            >
              {busy === (autoPaper ? "quick" : "queue")
                ? "Working…"
                : autoPaper
                  ? "Auto-paper fill"
                  : "Queue paper order"}
            </button>
            {autoPaper ? (
              <button
                className="button secondary"
                disabled={busy !== null || !quote || requiresStop}
                onClick={() => void submit(false)}
              >
                Queue only
              </button>
            ) : null}
          </div>
          <p className="footnote">
            Auto-paper skips the second click but still passes the same margin, fee, funding,
            liquidation, position, and daily-loss checks. It never places a live order.
            {requiresStop ? " A stop is required at 10x leverage or higher." : ""}
          </p>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">MARK WATCH</div>
              <h2>{market.data?.count ?? 0} symbols</h2>
            </div>
            <span className="muted">Refresh {2}s</span>
          </div>
          <div className="quote-list">
            {(market.data?.quotes ?? []).map((item) => (
              <button
                className={`quote-row ${item.symbol === symbol ? "active" : ""}`}
                key={item.symbol}
                onClick={() => setSymbol(item.symbol)}
              >
                <span><strong>{item.symbol}</strong><small>{formatPercent(item.funding_rate * 100, 4)} funding</small></span>
                <span className="numeric">{formatPrice(item.mark_price)}</span>
              </button>
            ))}
          </div>
          {market.data?.quotes.length === 0 ? (
            <div className="empty-state">Mark feed is starting or unavailable; using spot snapshots.</div>
          ) : null}
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">FAST CHART · {signals.data?.timeframe ?? "1m"}</div>
            <h2>{symbol}</h2>
          </div>
          <span className="muted">{candles.data?.count ?? 0} candles</span>
        </div>
        {candles.error ? <div className="notice error">{candles.error}</div> : null}
        <MiniChart points={candles.data?.points ?? []} />
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">LONG / SHORT BIAS</div>
            <h2>{tradeableSignals.length} ready of {signals.data?.count ?? 0}</h2>
          </div>
          <span className="muted">{signals.data?.timeframe ?? "1m"} scan</span>
        </div>
        {signals.error ? <div className="notice error">{signals.error}</div> : null}
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Side</th>
                <th>TF</th>
                <th>Score</th>
                <th>Margin</th>
                <th>Stop</th>
                <th>TP</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {(signals.data?.rows ?? []).map((row) => (
                <tr key={row.symbol}>
                  <td><strong>{row.symbol}</strong></td>
                  <td><StatusBadge label={titleCase(row.side)} tone={toneForBias(row.side)} /></td>
                  <td>{row.timeframe}</td>
                  <td className="numeric">{formatScore(row.composite)}</td>
                  <td className="numeric">{money(row.margin)}</td>
                  <td className="numeric">{formatPrice(row.stop_price)}</td>
                  <td className="numeric">{formatPrice(row.take_profit_price)}</td>
                  <td>
                    <StatusBadge
                      label={row.tradeable ? "Ready" : "Blocked"}
                      tone={row.tradeable ? "green" : "amber"}
                    />
                    {row.blockers.length ? (
                      <div className="muted table-note">{row.blockers[0]}</div>
                    ) : null}
                  </td>
                  <td>
                    <div className="button-row">
                      <button className="button secondary" onClick={() => loadSignal(row)}>Use</button>
                      <button
                        className="button approve"
                        disabled={busy !== null || !row.tradeable}
                        onClick={() => void queueSignal(row)}
                      >
                        Queue
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {signals.data?.rows.length === 0 ? (
                <tr><td colSpan={9}><div className="empty-state">No futures signals yet.</div></td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">OPEN POSITIONS</div>
            <h2>{state.positions.length} / {state.max_positions}</h2>
          </div>
          <span className="muted">Unrealized {money(state.unrealized_pnl)}</span>
        </div>
        {state.positions.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Side</th>
                  <th>Entry</th>
                  <th>Mark</th>
                  <th>Liq.</th>
                  <th>Margin</th>
                  <th>ROE</th>
                  <th>uPnL</th>
                  <th>Funding</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {state.positions.map((position) => (
                  <tr key={position.id}>
                    <td><strong>{position.symbol}</strong><div className="muted table-note">{position.leverage}x</div></td>
                    <td><StatusBadge label={titleCase(position.side)} tone={toneForBias(position.side)} /></td>
                    <td className="numeric">{formatPrice(position.entry_price)}</td>
                    <td className="numeric">{formatPrice(position.mark_price)}</td>
                    <td className="numeric">{formatPrice(position.liquidation_price)}</td>
                    <td className="numeric">{money(position.margin)}</td>
                    <td className={`numeric ${position.roe_pct >= 0 ? "positive" : "negative"}`}>
                      {formatPercent(position.roe_pct, 1)}
                    </td>
                    <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>
                      {money(position.unrealized_pnl)}
                    </td>
                    <td className="numeric">{money(position.funding_accrued)}</td>
                    <td>
                      <button
                        className="button secondary"
                        disabled={busy !== null}
                        onClick={() =>
                          void act(`close-${position.id}`, () =>
                            sendJson<FuturesActionResponse>(
                              `/api/futures/positions/${position.id}/close`,
                              "POST",
                            ),
                          )
                        }
                      >
                        Close
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">No open futures positions. Capital is ready.</div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">MANUAL APPROVAL QUEUE</div>
            <h2>{pending.length ? `${pending.length} waiting` : "Clear"}</h2>
          </div>
          <span className="muted">{recent.length} recent decisions</span>
        </div>
        {pending.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Side</th>
                  <th>Margin</th>
                  <th>Lev.</th>
                  <th>Stop</th>
                  <th>TP</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {pending.map((order) => (
                  <tr key={order.id}>
                    <td><strong>{order.symbol}</strong></td>
                    <td><StatusBadge label={titleCase(order.side)} tone={toneForBias(order.side)} /></td>
                    <td className="numeric">{money(order.margin)}</td>
                    <td className="numeric">{order.leverage}x</td>
                    <td className="numeric">{formatPrice(order.stop_price)}</td>
                    <td className="numeric">{formatPrice(order.take_profit_price)}</td>
                    <td>
                      <div className="button-row">
                        <button
                          className="button approve"
                          disabled={busy !== null}
                          onClick={() =>
                            void act(`approve-${order.id}`, () =>
                              sendJson<FuturesActionResponse>(
                                `/api/futures/orders/${order.id}/approve`,
                                "POST",
                              ),
                            )
                          }
                        >
                          Approve
                        </button>
                        <button
                          className="button secondary"
                          disabled={busy !== null}
                          onClick={() =>
                            void act(`reject-${order.id}`, () =>
                              sendJson<FuturesActionResponse>(
                                `/api/futures/orders/${order.id}/reject?reason=${encodeURIComponent("Rejected in futures dashboard")}`,
                                "POST",
                              ),
                            )
                          }
                        >
                          Reject
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">No pending futures orders.</div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">ORDER LOG</div>
            <h2>Recent futures decisions</h2>
          </div>
          <span className="muted">Funding paid {money(state.funding_paid)}</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Side</th>
                <th>Status</th>
                <th>Margin</th>
                <th>Fill</th>
                <th>Fee</th>
                <th>Created</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((order) => (
                <tr key={order.id}>
                  <td>{order.symbol}</td>
                  <td>{titleCase(order.side)}</td>
                  <td>
                    <StatusBadge
                      label={titleCase(order.status)}
                      tone={order.status === "filled" ? "green" : order.status === "rejected" ? "red" : "gray"}
                    />
                  </td>
                  <td className="numeric">{money(order.margin)}</td>
                  <td className="numeric">{formatPrice(order.fill_price)}</td>
                  <td className="numeric">{money(order.fee)}</td>
                  <td>{formatTime(order.created_at)}</td>
                  <td className="muted">{order.rejection_reason ?? "—"}</td>
                </tr>
              ))}
              {recent.length === 0 ? (
                <tr><td colSpan={8}><div className="empty-state">No futures orders yet.</div></td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
