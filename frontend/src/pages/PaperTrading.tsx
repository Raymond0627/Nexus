import { useState } from "react";
import { Link } from "react-router-dom";
import { sendJson } from "../api";
import { useApi } from "../hooks/useApi";
import type {
  PaperAccount,
  PaperActionResponse,
  SignalsResponse,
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

export function PaperTrading() {
  const account = useApi<PaperAccount>("/api/paper/account");
  const signals = useApi<SignalsResponse>("/api/intelligence/signals");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function refreshAll() {
    await Promise.all([account.reload(), signals.reload()]);
  }

  async function act(key: string, action: () => Promise<PaperActionResponse>) {
    setBusy(key);
    setNotice(null);
    setActionError(null);
    try {
      const result = await action();
      setNotice(result.message);
      await refreshAll();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Action failed");
    } finally {
      setBusy(null);
    }
  }

  if (account.loading && !account.data) {
    return <div className="page-state">Loading the paper account…</div>;
  }
  if (account.error || !account.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the paper account.</strong>
        <span>{account.error ?? "Unknown API error"}</span>
        <button onClick={() => void refreshAll()}>Retry</button>
      </div>
    );
  }

  const state = account.data;
  const pending = state.orders.filter((order) => order.status === "pending");
  const recent = state.orders.filter((order) => order.status !== "pending").slice(0, 12);
  const tradeable = (signals.data?.rows ?? []).filter((row) => row.tradeable);

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PAPER EXECUTION · PHASE 12</div>
          <h1>Manual approvals, simulated fills</h1>
          <p className="muted">
            No order reaches the market. Every fill uses the latest public price plus configured
            fees and slippage, and must pass the Phase 11 risk gates.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">Updated {formatTime(new Date().toISOString())}</span>
          <button className="button secondary" onClick={() => void refreshAll()}>
            Refresh
          </button>
        </div>
      </div>

      {notice ? <div className="notice success">{notice}</div> : null}
      {actionError ? <div className="notice error">{actionError}</div> : null}

      <div className="stat-grid">
        <StatCard
          label="Paper equity"
          value={money(state.equity)}
          hint={`Cash ${money(state.cash)}`}
        />
        <StatCard
          label="Today's P&L"
          value={formatPercent(state.today_pnl_pct)}
          hint={`Daily stop at -${state.daily_loss_limit_pct.toFixed(2)}%`}
          tone={state.today_pnl_pct >= 0 ? "positive" : "negative"}
        />
        <StatCard
          label="Exposure"
          value={money(state.exposure)}
          hint={`Limit ${state.max_total_exposure_pct.toFixed(0)}% of equity`}
        />
        <StatCard
          label="Open positions"
          value={`${state.open_positions} / ${state.max_open_positions}`}
          hint={`Max drawdown ${formatPercent(state.max_drawdown_pct)}`}
        />
      </div>

      <div className="action-bar">
        <button
          className="button secondary"
          disabled={busy !== null}
          onClick={() =>
            void act("stops", () =>
              sendJson<PaperActionResponse>("/api/paper/check-stops", "POST"),
            )
          }
        >
          {busy === "stops" ? "Checking…" : "Check stops now"}
        </button>
        <Link className="button secondary" to="/portfolio">
          Open risk dashboard →
        </Link>
        <span className="muted action-note">
          {pending.length} pending · {state.positions.length} open · {recent.length} recent
        </span>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">MANUAL APPROVAL QUEUE</div>
            <h2>{pending.length ? `${pending.length} order(s) waiting` : "No pending orders"}</h2>
          </div>
          <StatusBadge
            label={pending.length ? "Approval required" : "Clear"}
            tone={pending.length ? "amber" : "green"}
            dot
          />
        </div>
        {pending.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Stake</th>
                  <th>Requested</th>
                  <th>Stop</th>
                  <th>Created</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {pending.map((order) => (
                  <tr key={order.id}>
                    <td><strong>{order.symbol}</strong></td>
                    <td className="numeric">{money(order.stake_amount)}</td>
                    <td className="numeric">{formatPrice(order.requested_price)}</td>
                    <td className="numeric">{formatPrice(order.stop_price)}</td>
                    <td>{formatTime(order.created_at)}</td>
                    <td>
                      <div className="button-row">
                        <button
                          className="button approve"
                          disabled={busy !== null}
                          onClick={() =>
                            void act(`approve-${order.id}`, () =>
                              sendJson<PaperActionResponse>(
                                `/api/paper/orders/${order.id}/approve`,
                                "POST",
                              ),
                            )
                          }
                        >
                          {busy === `approve-${order.id}` ? "Filling…" : "Approve"}
                        </button>
                        <button
                          className="button secondary"
                          disabled={busy !== null}
                          onClick={() =>
                            void act(`reject-${order.id}`, () =>
                              sendJson<PaperActionResponse>(
                                `/api/paper/orders/${order.id}/reject?reason=${encodeURIComponent("Rejected in dashboard")}`,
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
          <div className="empty-state">
            Queue a tradeable signal below, or create one from the API. Nothing fills without a
            second approval.
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">SIGNAL QUEUE</div>
            <h2>Tradeable ideas</h2>
          </div>
          <Link className="text-link" to="/intelligence">View all intelligence →</Link>
        </div>
        {signals.error ? (
          <div className="notice error">{signals.error}</div>
        ) : tradeable.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Side</th>
                  <th>Composite</th>
                  <th>P(long)</th>
                  <th>Stake</th>
                  <th>Stop</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {tradeable.map((row) => (
                  <tr key={row.symbol}>
                    <td><strong>{row.symbol}</strong></td>
                    <td><StatusBadge label={titleCase(row.side)} tone={toneForBias(row.side)} /></td>
                    <td className="numeric">{formatScore(row.composite)}</td>
                    <td className="numeric">
                      {row.prediction_probability === null
                        ? "—"
                        : formatPercent(row.prediction_probability * 100, 1)}
                    </td>
                    <td className="numeric">{money(row.stake)}</td>
                    <td className="numeric">{formatPrice(row.stop_price)}</td>
                    <td>
                      <button
                        className="button approve"
                        disabled={busy !== null}
                        onClick={() =>
                          void act(`queue-${row.symbol}`, () =>
                            sendJson<PaperActionResponse>("/api/paper/orders/from-signal", "POST", {
                              symbol: row.symbol,
                            }),
                          )
                        }
                      >
                        {busy === `queue-${row.symbol}` ? "Queueing…" : "Queue order"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            No signal currently passes model confirmation and every risk gate. A no-trade state is a
            valid outcome.
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">OPEN POSITIONS</div>
            <h2>{state.positions.length} position(s)</h2>
          </div>
          <span className="muted">Unrealized {money(state.unrealized_pnl)}</span>
        </div>
        {state.positions.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Quantity</th>
                  <th>Entry</th>
                  <th>Current</th>
                  <th>Stop</th>
                  <th>Unrealized</th>
                  <th>Opened</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {state.positions.map((position) => (
                  <tr key={position.id}>
                    <td><strong>{position.symbol}</strong></td>
                    <td className="numeric">{position.quantity.toFixed(6)}</td>
                    <td className="numeric">{formatPrice(position.entry_price)}</td>
                    <td className="numeric">{formatPrice(position.current_price)}</td>
                    <td className="numeric">{formatPrice(position.stop_price)}</td>
                    <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>
                      {money(position.unrealized_pnl)}
                    </td>
                    <td>{formatTime(position.entry_time)}</td>
                    <td>
                      <button
                        className="button secondary"
                        disabled={busy !== null}
                        onClick={() =>
                          void act(`close-${position.id}`, () =>
                            sendJson<PaperActionResponse>(
                              `/api/paper/positions/${position.id}/close`,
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
          <div className="empty-state">No open paper positions.</div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">ORDER LOG</div>
            <h2>Recent decisions</h2>
          </div>
          <span className="muted">Realized P&L {money(state.realized_pnl)}</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Status</th>
                <th>Stake</th>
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
                  <td>
                    <StatusBadge
                      label={titleCase(order.status)}
                      tone={
                        order.status === "filled"
                          ? "green"
                          : order.status === "rejected"
                            ? "red"
                            : "gray"
                      }
                    />
                  </td>
                  <td className="numeric">{money(order.stake_amount)}</td>
                  <td className="numeric">{formatPrice(order.fill_price)}</td>
                  <td className="numeric">{formatPrice(order.fee ?? null)}</td>
                  <td>{formatTime(order.created_at)}</td>
                  <td className="muted">{order.rejection_reason ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
