import { useMemo, useState } from "react";
import { sendJson } from "../api";
import { useApi } from "../hooks/useApi";
import type {
  BotBacktestResponse,
  BotSummary,
  BotToggleResponse,
  BotsResponse,
  DirectionalResponse,
} from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { formatPercent, formatPrice, formatScore, formatTime, titleCase } from "../format";

const COLORS: Record<string, string> = {
  momentum: "#fcd535",
  sentiment: "#3b82f6",
  ensemble: "#0ecb81",
};

function money(value: number): string {
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function EquityOverlay({
  bots,
}: {
  bots: Array<{ key: string; name: string; equity_curve: Array<{ time: string; equity: number }> }>;
}) {
  const series = bots
    .map((bot) => ({ bot, points: bot.equity_curve.slice(-240) }))
    .filter((item) => item.points.length > 1);
  if (!series.length) {
    return <div className="empty-state">Equity curves appear after the bots start trading.</div>;
  }
  const values = series.flatMap((item) => item.points.map((point) => point.equity));
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || Math.max(1, max * 0.001);
  const width = 860;
  const height = 250;
  const padding = 12;
  return (
    <div className="bot-equity-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Bot equity comparison">
        {series.map(({ bot, points }) => {
          const path = points
            .map((point, index) => {
              const x = padding + (index / Math.max(1, points.length - 1)) * (width - padding * 2);
              const y = height - padding - ((point.equity - min) / span) * (height - padding * 2);
              return `${x.toFixed(2)},${y.toFixed(2)}`;
            })
            .join(" ");
          return (
            <polyline
              key={bot.key}
              points={path}
              fill="none"
              stroke={COLORS[bot.key] ?? "#fff"}
              strokeWidth="2.2"
            />
          );
        })}
      </svg>
      <div className="bot-equity-legend">
        {series.map(({ bot }) => (
          <span key={bot.key}><i style={{ background: COLORS[bot.key] }} />{bot.name}</span>
        ))}
        <span className="muted">Low {money(min)} · High {money(max)}</span>
      </div>
    </div>
  );
}

export function BotLab() {
  const bots = useApi<BotsResponse>("/api/bots", undefined, { ttlMs: 2000, refreshMs: 5000 });
  const directional = useApi<DirectionalResponse>("/api/intelligence/directional", undefined, {
    ttlMs: 10_000,
    refreshMs: 20_000,
  });
  const backtest = useApi<BotBacktestResponse>("/api/bots/backtest", undefined, {
    ttlMs: 60_000,
    refreshMs: 60_000,
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  async function toggle(bot: BotSummary) {
    const action = bot.enabled ? "stop" : "start";
    setBusy(`${bot.key}-${action}`);
    setNotice(null);
    setError(null);
    try {
      const result = await sendJson<BotToggleResponse>(`/api/bots/${bot.key}/${action}`, "POST");
      setNotice(result.message);
      await bots.reload();
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : "Bot action failed");
    } finally {
      setBusy(null);
    }
  }

  const data = bots.data?.bots ?? [];
  const selectedBot = data.find((bot) => bot.key === selected) ?? data[0] ?? null;
  const longCount = useMemo(
    () => directional.data?.rows.filter((row) => row.direction === "long").length ?? 0,
    [directional.data],
  );
  const shortCount = useMemo(
    () => directional.data?.rows.filter((row) => row.direction === "short").length ?? 0,
    [directional.data],
  );

  if (bots.loading && !bots.data) return <div className="page-state">Loading bot accounts…</div>;
  if (bots.error || !bots.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load Bot Lab.</strong>
        <span>{bots.error ?? "Unknown API error"}</span>
        <button onClick={() => void bots.reload()}>Retry</button>
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">BOT LAB · PAPER FUTURES</div>
          <h1>Three models, one fair comparison</h1>
          <p className="muted">
            Each bot has its own $10,000 paper account, 1m entries, 5–30 minute holds, 0.25% risk
            per trade, and 3x default leverage up to 30x. Start each model explicitly.
          </p>
        </div>
        <div className="heading-actions">
          <StatusBadge label="Paper only" tone="green" dot />
          <button className="button secondary" onClick={() => void bots.reload()}>Refresh</button>
        </div>
      </div>

      {notice ? <div className="notice success">{notice}</div> : null}
      {error ? <div className="notice error">{error}</div> : null}

      {backtest.data?.available && backtest.data.bots?.length ? (
        <section className="card backtest-card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">PRE-START REPLAY · MODEL HOLDOUT</div>
              <h2>Holdout comparison</h2>
            </div>
            <StatusBadge label={`${backtest.data.bars ?? 0} 1m bars`} tone="teal" />
          </div>
          <div className="backtest-meta">
            <span>Model <strong>{backtest.data.model_version}</strong></span>
            <span>
              Window{" "}
              <strong>
                {formatTime(backtest.data.holdout_start ?? null)} → {formatTime(backtest.data.holdout_end ?? null)}
              </strong>
            </span>
            <span>Assets <strong>{backtest.data.assets}</strong></span>
            <span>
              News <strong>{backtest.data.news_events}</strong> · AI{" "}
              <strong>{backtest.data.ai_events}</strong>
            </span>
            <span>
              Risk <strong>{backtest.data.risk_per_trade_pct}%</strong> · Leverage{" "}
              <strong>{backtest.data.leverage}x</strong> · Hold{" "}
              <strong>{backtest.data.time_stop_minutes}m</strong>
            </span>
          </div>
          <EquityOverlay bots={backtest.data.bots} />
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Model</th><th>Equity</th><th>Net profit</th><th>Return</th><th>Win rate</th>
                  <th>Profit factor</th><th>Max DD</th><th>Trades</th><th>Long / Short</th><th>Fees</th>
                </tr>
              </thead>
              <tbody>
                {backtest.data.bots.map((bot) => (
                  <tr key={bot.key}>
                    <td><strong>{bot.name}</strong></td>
                    <td className="numeric">{money(bot.equity)}</td>
                    <td className={`numeric ${bot.net_profit >= 0 ? "positive" : "negative"}`}>
                      {money(bot.net_profit)}
                    </td>
                    <td className={`numeric ${bot.return_pct >= 0 ? "positive" : "negative"}`}>
                      {formatPercent(bot.return_pct)}
                    </td>
                    <td className="numeric">{formatPercent(bot.win_rate, 1)}</td>
                    <td className="numeric">{bot.profit_factor ? formatScore(bot.profit_factor) : "—"}</td>
                    <td className="numeric negative">{formatPercent(bot.max_drawdown_pct)}</td>
                    <td className="numeric">{bot.trades}</td>
                    <td className="numeric">{bot.long_trades} / {bot.short_trades}</td>
                    <td className="numeric">{money(bot.fees_paid)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="footnote">
            Models A and B are long-biased: pure 1m technical/news shorts were negative after
            fees in the holdout. Model C is the long/short model and was profitable on both
            sides. {backtest.data.live_only?.join(" · ")}
          </p>
          <p className="footnote">
            The model never trained on these dates, but the strategy thresholds were selected on
            this window. Treat this as a screening test; the live seven-day paper run is the real
            check.
          </p>
          <p className="footnote">{backtest.data.disclaimer}</p>
        </section>
      ) : (
        <section className="card">
          <div className="empty-state">
            No out-of-sample backtest yet. Run{" "}
            <code>python -m nexus.cli backtest-bots</code> to compare the three models on the
            directional model&apos;s holdout before starting them.
          </div>
        </section>
      )}

      <div className="stat-grid">
        {data.map((bot) => (
          <StatCard
            key={bot.key}
            label={bot.name}
            value={money(bot.equity)}
            hint={`${formatPercent(bot.return_pct)} · win ${bot.win_rate.toFixed(1)}% · ${bot.trades} trades`}
            tone={bot.net_profit >= 0 ? "positive" : "negative"}
          />
        ))}
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">EQUITY COMPARISON</div>
            <h2>Net return by model</h2>
          </div>
          <span className="muted">{formatTime(bots.data.as_of)}</span>
        </div>
        <EquityOverlay bots={data} />
      </section>

      <div className="bot-grid">
        {data.map((bot) => (
          <section className={`card bot-card ${selectedBot?.key === bot.key ? "selected" : ""}`} key={bot.key} onClick={() => setSelected(bot.key)}>
            <div className="bot-card-head">
              <div>
                <div className="eyebrow">{bot.strategy.replace("_", " ").toUpperCase()}</div>
                <h2>{bot.name}</h2>
                <div className="muted">{bot.model_version ?? "rules only"}</div>
              </div>
              <StatusBadge label={bot.enabled ? "Running" : "Stopped"} tone={bot.enabled ? "green" : "gray"} dot />
            </div>
            <div className="bot-metrics">
              <div><span>Equity</span><strong>{money(bot.equity)}</strong></div>
              <div><span>Net P&L</span><strong className={bot.net_profit >= 0 ? "positive" : "negative"}>{money(bot.net_profit)}</strong></div>
              <div><span>Win rate</span><strong>{formatPercent(bot.win_rate, 1)}</strong></div>
              <div><span>Profit factor</span><strong>{bot.profit_factor ? formatScore(bot.profit_factor) : "—"}</strong></div>
              <div><span>Max DD</span><strong className="negative">{formatPercent(bot.max_drawdown_pct)}</strong></div>
              <div><span>Trades</span><strong>{bot.trades} · {bot.open_positions.length} open</strong></div>
            </div>
            <div className="bot-card-actions">
              <button
                className={`button ${bot.enabled ? "secondary" : "approve"}`}
                disabled={busy !== null}
                onClick={(event) => { event.stopPropagation(); void toggle(bot); }}
              >
                {busy === `${bot.key}-${bot.enabled ? "stop" : "start"}`
                  ? "Working…"
                  : bot.enabled ? "Stop bot" : "Start bot"}
              </button>
              <span className="muted">Risk {formatPercent(bot.return_pct)}</span>
            </div>
          </section>
        ))}
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">COMPARISON</div>
            <h2>Profit, win rate, drawdown</h2>
          </div>
          <span className="muted">Same fees, slippage, funding, and starting balance</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Model</th><th>Status</th><th>Equity</th><th>Net profit</th><th>Win rate</th>
                <th>Profit factor</th><th>Max DD</th><th>Trades</th><th>Fees</th><th>Open</th>
              </tr>
            </thead>
            <tbody>
              {data.map((bot) => (
                <tr key={bot.key} className="clickable-row" onClick={() => setSelected(bot.key)}>
                  <td><strong>{bot.name}</strong><div className="muted table-note">{titleCase(bot.strategy.replace("_", " "))}</div></td>
                  <td><StatusBadge label={bot.enabled ? "Running" : "Stopped"} tone={bot.enabled ? "green" : "gray"} /></td>
                  <td className="numeric">{money(bot.equity)}</td>
                  <td className={`numeric ${bot.net_profit >= 0 ? "positive" : "negative"}`}>{money(bot.net_profit)}</td>
                  <td className="numeric">{formatPercent(bot.win_rate, 1)}</td>
                  <td className="numeric">{bot.profit_factor ? formatScore(bot.profit_factor) : "—"}</td>
                  <td className="numeric negative">{formatPercent(bot.max_drawdown_pct)}</td>
                  <td className="numeric">{bot.trades}</td>
                  <td className="numeric">{money(bot.fees_paid)}</td>
                  <td className="numeric">{bot.open_positions.length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">DIRECTIONAL MODEL</div>
              <h2>{directional.data?.model?.version ?? "No 3-class model"}</h2>
            </div>
            {directional.data?.model ? (
              <StatusBadge label={`${directional.data.count} assets`} tone="teal" />
            ) : null}
          </div>
          {directional.data?.model ? (
            <>
              <div className="mini-grid">
                <div className="mini-stat"><span className="mini-label">Long</span><strong>{longCount}</strong></div>
                <div className="mini-stat"><span className="mini-label">Short</span><strong>{shortCount}</strong></div>
                <div className="mini-stat"><span className="mini-label">Accuracy</span><strong>{Number(directional.data.model.metrics.accuracy ?? 0).toFixed(3)}</strong></div>
                <div className="mini-stat"><span className="mini-label">Log loss</span><strong>{Number(directional.data.model.metrics.log_loss ?? 0).toFixed(3)}</strong></div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Asset</th><th>P(long)</th><th>P(short)</th><th>P(neutral)</th><th>Direction</th></tr></thead>
                  <tbody>
                    {(directional.data.rows ?? []).slice(0, 12).map((row) => (
                      <tr key={row.asset}>
                        <td><strong>{row.asset}</strong></td>
                        <td className="numeric">{formatPercent(row.p_long * 100, 1)}</td>
                        <td className="numeric">{formatPercent(row.p_short * 100, 1)}</td>
                        <td className="numeric">{formatPercent(row.p_neutral * 100, 1)}</td>
                        <td><StatusBadge label={titleCase(row.direction)} tone={row.direction === "long" ? "green" : row.direction === "short" ? "red" : "gray"} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <div className="empty-state">
              Run <code>python -m nexus.cli train-directional</code> to train the 3-class long/short model.
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">SELECTED BOT</div>
              <h2>{selectedBot?.name ?? "No bot"}</h2>
            </div>
            {selectedBot ? <span className="muted">{selectedBot.open_positions.length} open</span> : null}
          </div>
          {selectedBot ? (
            <>
              {selectedBot.open_positions.length ? (
                <div className="table-wrap">
                  <table>
                    <thead><tr><th>Asset</th><th>Side</th><th>Entry</th><th>Mark</th><th>Margin</th><th>uPnL</th></tr></thead>
                    <tbody>
                      {selectedBot.open_positions.map((position) => (
                        <tr key={position.id}>
                          <td><strong>{position.symbol}</strong></td>
                          <td>{titleCase(position.side)}</td>
                          <td className="numeric">{formatPrice(position.entry_price)}</td>
                          <td className="numeric">{formatPrice(position.mark_price)}</td>
                          <td className="numeric">{money(position.margin)}</td>
                          <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>{money(position.unrealized_pnl)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <div className="empty-state">No open positions for this bot.</div>}
              <div className="bot-decisions">
                {selectedBot.decisions.slice(0, 6).map((decision, index) => (
                  <div key={`${decision.created_at}-${index}`}>
                    <StatusBadge
                      label={decision.action.replace("_", " ")}
                      tone={decision.action.includes("open_long") ? "green" : decision.action.includes("open_short") ? "red" : "gray"}
                    />
                    <span>{decision.symbol} · {formatPercent(decision.confidence * 100, 1)} · {decision.reason}</span>
                  </div>
                ))}
              </div>
            </>
          ) : <div className="empty-state">No bot selected.</div>}
        </section>
      </div>
    </div>
  );
}
