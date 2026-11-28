import { useState } from "react";
import { sendJson } from "../api";
import { useApi } from "../hooks/useApi";
import type {
  KillSwitchResponse,
  ObservationResponse,
  PaperAccount,
  RiskStatusResponse,
} from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { formatPercent, formatPrice, formatTime, titleCase } from "../format";

function money(value: number): string {
  return `$${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function toneForCheck(status: string) {
  if (status === "ok") return "green" as const;
  if (status === "warn") return "amber" as const;
  return "red" as const;
}

function EquityCurve({ points }: { points: PaperAccount["equity_curve"] }) {
  if (points.length < 2) {
    return (
      <div className="empty-state">
        The equity curve appears after the scheduler records its first portfolio snapshots.
      </div>
    );
  }
  const sample = points.slice(-180);
  const values = sample.map((point) => point.equity);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || Math.max(1, max * 0.001);
  const width = 760;
  const height = 200;
  const padding = 12;
  const coordinates = sample.map((point, index) => {
    const x = padding + (index / (sample.length - 1)) * (width - padding * 2);
    const y = height - padding - ((point.equity - min) / span) * (height - padding * 2);
    return [x, y] as const;
  });
  const path = coordinates.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const last = sample[sample.length - 1];
  return (
    <div className="equity-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Paper equity curve">
        <polyline points={path} fill="none" stroke="var(--accent)" strokeWidth="2.5" />
      </svg>
      <div className="equity-meta">
        <span>Low {money(min)}</span>
        <span>High {money(max)}</span>
        <span>
          Latest {money(last.equity)} · drawdown {formatPercent(last.drawdown)}
        </span>
      </div>
    </div>
  );
}

export function Portfolio() {
  const risk = useApi<RiskStatusResponse>("/api/risk/status");
  const account = useApi<PaperAccount>("/api/paper/account");
  const observation = useApi<ObservationResponse>("/api/observation/status");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function refreshAll() {
    await Promise.all([risk.reload(), account.reload(), observation.reload()]);
  }

  async function toggleKillSwitch() {
    if (!risk.data) return;
    setBusy(true);
    setNotice(null);
    setActionError(null);
    try {
      const result = await sendJson<KillSwitchResponse>("/api/risk/kill-switch", "POST", {
        active: !risk.data.kill_switch_active,
      });
      setNotice(result.message);
      await refreshAll();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not change the kill switch");
    } finally {
      setBusy(false);
    }
  }

  if (risk.loading && !risk.data) {
    return <div className="page-state">Loading portfolio risk…</div>;
  }
  if (risk.error || !risk.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load portfolio risk.</strong>
        <span>{risk.error ?? "Unknown API error"}</span>
        <button onClick={() => void refreshAll()}>Retry</button>
      </div>
    );
  }

  const state = risk.data;
  const equity = Number(state.account.equity ?? 0);
  const cash = Number(state.account.cash ?? 0);
  const exposure = Number(state.account.exposure ?? 0);
  const today = Number(state.account.daily_pnl_pct ?? 0);
  const exposurePct = equity > 0 ? (exposure / equity) * 100 : 0;
  const blockers = state.checks.filter((check) => check.status === "blocked");

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PORTFOLIO & RISK · PHASE 11–12</div>
          <h1>Exposure, stops, and hard limits</h1>
          <p className="muted">
            Risk gates are evaluated before every order. The kill switch writes a local STOP file
            that blocks all new paper orders immediately.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">As of {formatTime(state.as_of)}</span>
          <button className="button secondary" onClick={() => void refreshAll()}>
            Refresh
          </button>
        </div>
      </div>

      {notice ? <div className="notice success">{notice}</div> : null}
      {actionError ? <div className="notice error">{actionError}</div> : null}
      {blockers.length ? (
        <div className="notice error">
          <strong>{blockers.length} risk gate(s) blocked.</strong>{" "}
          {blockers.map((check) => check.detail).join(" · ")}
        </div>
      ) : null}

      <div className="stat-grid">
        <StatCard label="Equity" value={money(equity)} hint={`Cash ${money(cash)}`} />
        <StatCard
          label="Day P&L"
          value={formatPercent(today)}
          hint={`Limit -${Number(state.limits.daily_loss_limit_pct).toFixed(2)}%`}
          tone={today >= 0 ? "positive" : "negative"}
        />
        <StatCard
          label="Exposure"
          value={formatPercent(exposurePct, 1)}
          hint={`${money(exposure)} of ${money(equity)}`}
        />
        <StatCard
          label="Kill switch"
          value={state.kill_switch_active ? "ACTIVE" : "Clear"}
          hint={state.kill_switch_path}
          tone={state.kill_switch_active ? "negative" : "neutral"}
        />
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">PHASE 15 · SEVEN-DAY OBSERVATION</div>
            <h2>
              {observation.data?.started
                ? `${observation.data.elapsed_days.toFixed(1)} of ${observation.data.required_days} days`
                : "Observation not started"}
            </h2>
          </div>
          <StatusBadge
            label={
              observation.data?.complete
                ? "Time gate reached"
                : observation.data?.started
                  ? "Observing"
                  : "Not started"
            }
            tone={observation.data?.complete ? "green" : observation.data?.started ? "teal" : "amber"}
            dot
          />
        </div>
        {observation.data?.started ? (
          <>
            <div className="progress-track">
              <span
                style={{
                  width: `${Math.min(
                    100,
                    (observation.data.elapsed_days / observation.data.required_days) * 100,
                  )}%`,
                }}
              />
            </div>
            <div className="equity-meta">
              <span>Started {formatTime(observation.data.started_at)}</span>
              <span>{observation.data.remaining_days.toFixed(1)} days remaining</span>
              <span>{observation.data.snapshots.toLocaleString()} equity snapshots</span>
              <span>Latest {formatTime(observation.data.latest_snapshot)}</span>
            </div>
            <p className="footnote">{observation.data.note}</p>
          </>
        ) : (
          <div className="empty-state">
            {observation.data?.note ?? "Observation marker unavailable."} The gate cannot be
            compressed; run the paper system continuously for seven real days.
          </div>
        )}
      </section>

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">RISK GATES</div>
              <h2>{blockers.length ? "Blocked" : "All clear"}</h2>
            </div>
            <StatusBadge
              label={blockers.length ? "No new orders" : "Orders allowed"}
              tone={blockers.length ? "red" : "green"}
              dot
            />
          </div>
          <div className="check-list">
            {state.checks.map((check) => (
              <div className="check-row" key={check.key}>
                <div>
                  <strong>{check.label}</strong>
                  <div className="muted">{check.detail}</div>
                </div>
                <StatusBadge label={titleCase(check.status)} tone={toneForCheck(check.status)} />
              </div>
            ))}
          </div>
          <button
            className={`button ${state.kill_switch_active ? "secondary" : "danger"}`}
            disabled={busy}
            onClick={() => void toggleKillSwitch()}
          >
            {busy
              ? "Working…"
              : state.kill_switch_active
                ? "Clear kill switch"
                : "Activate kill switch"}
          </button>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">CONFIGURED LIMITS</div>
              <h2>Paper-only guardrails</h2>
            </div>
          </div>
          <div className="limit-list">
            {Object.entries(state.limits).map(([key, value]) => (
              <div className="limit-row" key={key}>
                <span>{titleCase(key.split("_").join(" "))}</span>
                <strong>{value}</strong>
              </div>
            ))}
          </div>
          <p className="footnote">
            Risk per trade is a percentage of equity. Stop distance comes from ATR, then the stake
            is capped by maximum stake and available cash.
          </p>
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">EQUITY CURVE</div>
            <h2>Paper performance</h2>
          </div>
          {account.data ? (
            <span className="muted">
              Realized {money(account.data.realized_pnl)} · fees {money(account.data.fees_paid)}
            </span>
          ) : null}
        </div>
        {account.data ? (
          <EquityCurve points={account.data.equity_curve} />
        ) : (
          <div className="empty-state">Account details are unavailable.</div>
        )}
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">OPEN EXPOSURE</div>
            <h2>{account.data?.positions.length ?? 0} position(s)</h2>
          </div>
          <span className="muted">
            {state.open_symbols.length ? state.open_symbols.join(" · ") : "No open symbols"}
          </span>
        </div>
        {account.data?.positions.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Stake</th>
                  <th>Current value</th>
                  <th>Weight</th>
                  <th>Stop</th>
                  <th>Unrealized</th>
                  <th>Opened</th>
                </tr>
              </thead>
              <tbody>
                {account.data.positions.map((position) => {
                  const value = position.quantity * position.current_price;
                  return (
                    <tr key={position.id}>
                      <td><strong>{position.symbol}</strong></td>
                      <td className="numeric">{money(position.stake_amount)}</td>
                      <td className="numeric">{money(value)}</td>
                      <td className="numeric">
                        {formatPercent(equity > 0 ? (value / equity) * 100 : 0, 1)}
                      </td>
                      <td className="numeric">{formatPrice(position.stop_price)}</td>
                      <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>
                        {money(position.unrealized_pnl)}
                      </td>
                      <td>{formatTime(position.entry_time)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">No open exposure. Capital is fully in cash.</div>
        )}
      </section>
    </div>
  );
}
