import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { OverviewResponse } from "../types";
import { EngineCard } from "../components/EngineCard";
import { StatCard } from "../components/StatCard";
import {
  StatusBadge,
  toneForBias,
  toneForTrend,
  toneForVolatility,
} from "../components/StatusBadge";
import {
  formatCompact,
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
  titleCase,
} from "../format";

export function Overview() {
  const { data, error, loading, reload } = useApi<OverviewResponse>("/api/overview");

  if (loading && !data) {
    return <div className="page-state">Loading the NEXUS workspace…</div>;
  }
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the overview.</strong>
        <span>{error ?? "Unknown API error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }

  const { account, regime, opportunities, engines, health, recent_events, latest_news } = data;

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">MARKET OVERVIEW</div>
          <h1>One workspace for market intelligence</h1>
          <p className="muted">
            Five intelligence engines, a calibrated prediction baseline, and a manual-approval
            paper simulator in one local workspace.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">As of {formatTime(data.as_of)}</span>
          <button className="button secondary" onClick={() => void reload()}>
            Refresh
          </button>
        </div>
      </div>

      <div className="stat-grid">
        <StatCard
          label="Virtual equity"
          value={`$${account.equity.toLocaleString("en-US", { maximumFractionDigits: 0 })}`}
          hint={`Starting balance · ${account.paper_mode ? "paper" : "unknown"} mode`}
        />
        <StatCard
          label="Today's P&L"
          value={formatPercent(account.today_pnl_pct)}
          hint="Paper account, marked to latest ticker"
          tone={account.today_pnl_pct >= 0 ? "positive" : "negative"}
        />
        <StatCard
          label="Open positions"
          value={`${account.open_positions} / ${account.max_open_positions}`}
          hint={account.manual_approval_required ? "Manual approval required" : "Approval gate"}
        />
        <StatCard
          label="Max drawdown"
          value={formatPercent(account.max_drawdown_pct)}
          hint="Paper equity curve"
        />
      </div>

      <div className="two-column">
        <section className="card regime-card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">MARKET REGIME</div>
              <h2>{regime.label}</h2>
            </div>
            <StatusBadge label="Technical breadth" tone="teal" dot />
          </div>
          <div className="breadth-bar" aria-label="Trend breadth">
            <span className="breadth-bull" style={{ width: `${regime.bull_pct}%` }} />
            <span className="breadth-bear" style={{ width: `${regime.bear_pct}%` }} />
            <span className="breadth-sideways" style={{ width: `${regime.sideways_pct}%` }} />
          </div>
          <div className="breadth-legend">
            <span><i className="dot green" /> Bull {regime.bull_pct.toFixed(1)}%</span>
            <span><i className="dot red" /> Bear {regime.bear_pct.toFixed(1)}%</span>
            <span><i className="dot amber" /> Sideways {regime.sideways_pct.toFixed(1)}%</span>
            <span className="muted">High volatility {regime.high_volatility_pct.toFixed(1)}%</span>
          </div>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">DATA HEALTH</div>
              <h2>{health.assets} assets · {health.candles.toLocaleString()} candles</h2>
            </div>
            <StatusBadge
              label={health.status}
              tone={health.status === "ok" ? "green" : "amber"}
              dot
            />
          </div>
          <div className="mini-grid">
            {Object.entries(health.by_timeframe).map(([timeframe, item]) => (
              <div className="mini-stat" key={timeframe}>
                <span className="mini-label">{timeframe}</span>
                <strong>{item.count.toLocaleString()}</strong>
                <span className="muted">Last {formatTime(item.last)}</span>
              </div>
            ))}
            {Object.keys(health.by_timeframe).length === 0 ? (
              <div className="muted">No candles loaded yet.</div>
            ) : null}
          </div>
          {health.warnings.length ? (
            <ul className="warning-list">
              {health.warnings.map((warning) => <li key={warning}>{warning}</li>)}
            </ul>
          ) : null}
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">TOP TECHNICAL SCORES</div>
            <h2>Opportunities to review</h2>
          </div>
          <Link className="text-link" to="/markets">View all markets →</Link>
        </div>
        {opportunities.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Price</th>
                  <th>24h</th>
                  <th>Volume</th>
                  <th>Trend</th>
                  <th>Volatility</th>
                  <th>Score</th>
                  <th>Bias</th>
                </tr>
              </thead>
              <tbody>
                {opportunities.map((row) => (
                  <tr key={row.symbol} className="clickable-row">
                    <td>
                      <Link to={`/asset?symbol=${encodeURIComponent(row.symbol)}`} className="asset-link">
                        <span className="asset-symbol">{row.symbol}</span>
                        <span className="asset-rank">#{row.rank}</span>
                      </Link>
                    </td>
                    <td>{formatPrice(row.price)}</td>
                    <td className={row.change_24h_pct !== null && row.change_24h_pct < 0 ? "negative" : "positive"}>
                      {formatPercent(row.change_24h_pct)}
                    </td>
                    <td>{formatCompact(row.quote_volume)}</td>
                    <td><StatusBadge label={titleCase(row.trend_regime)} tone={toneForTrend(row.trend_regime)} /></td>
                    <td><StatusBadge label={titleCase(row.volatility_regime)} tone={toneForVolatility(row.volatility_regime)} /></td>
                    <td className="score-cell">{formatScore(row.technical_score)}</td>
                    <td><StatusBadge label={titleCase(row.bias)} tone={toneForBias(row.bias)} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            No technical scores yet. Download candles and refresh the workspace.
          </div>
        )}
      </section>

      <section>
        <div className="section-heading">
          <div>
            <div className="eyebrow">LATEST NEWS</div>
            <h2>What the market is talking about</h2>
          </div>
          <Link className="text-link" to="/newsroom">Open Newsroom →</Link>
        </div>
        {latest_news.length ? (
          <div className="overview-news-grid">
            {latest_news.map((row) => (
              <Link to="/newsroom" className="overview-news-card" key={row.event_id}>
                <div className="news-source">{row.source} · {formatTime(row.published_at)}</div>
                <div className="news-title">{row.title}</div>
                <div className="news-card-bottom">
                  <span className="asset-chips">
                    {row.assets.map((asset) => <span className="asset-chip" key={asset}>{asset}</span>)}
                  </span>
                  <StatusBadge label={titleCase(row.direction)} tone={toneForBias(row.direction)} />
                </div>
              </Link>
            ))}
          </div>
        ) : (
          <div className="empty-state">
            No news yet. Run <code>python -m nexus.cli news --no-ai</code> to fetch free RSS feeds.
          </div>
        )}
      </section>

      <section>
        <div className="section-heading">
          <div>
            <div className="eyebrow">ENGINE &amp; EXECUTION STATUS</div>
            <h2>What is connected</h2>
          </div>
        </div>
        <div className="engine-grid">
          {engines.map((engine) => <EngineCard engine={engine} key={engine.key} />)}
        </div>
      </section>

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">RECENT EVENTS</div>
              <h2>System log</h2>
            </div>
          </div>
          {recent_events.length ? (
            <ul className="event-list">
              {recent_events.map((event) => (
                <li key={`${event.timestamp}-${event.message}`}>
                  <StatusBadge
                    label={event.severity}
                    tone={event.severity === "error" ? "red" : event.severity === "warning" ? "amber" : "gray"}
                  />
                  <div>
                    <div>{event.message}</div>
                    <span className="muted">{event.component} · {formatTime(event.timestamp)}</span>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="empty-state">No system events yet. The data pipeline is quiet.</div>
          )}
        </section>

        <section className="card paper-note">
          <div className="eyebrow">PAPER TRADING</div>
          <h2>Approval queue is empty</h2>
          <p>
            Order simulation, manual approvals, fees, slippage, and the portfolio ledger
            arrive in Phase 12. No live order endpoint exists in this codebase.
          </p>
          <div className="paper-note-grid">
            <div><span className="mini-label">Risk / trade</span><strong>0.5%</strong></div>
            <div><span className="mini-label">Daily stop</span><strong>2.0%</strong></div>
            <div><span className="mini-label">Leverage</span><strong>Disabled</strong></div>
          </div>
        </section>
      </div>
    </div>
  );
}
