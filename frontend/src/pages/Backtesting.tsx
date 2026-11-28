import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { PredictionsResponse } from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge } from "../components/StatusBadge";
import { formatPercent, formatTime } from "../format";

interface BacktestPoint {
  trade: number;
  equity: number;
  drawdown: number;
}

interface BacktestTrade {
  asset: string;
  open_time: string;
  probability: number;
  gross_return: number;
  net_return: number;
  win: boolean;
}

function numberFrom(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function BacktestCurve({ points }: { points: BacktestPoint[] }) {
  if (points.length < 2) return <div className="empty-state">Not enough trades to draw a curve.</div>;
  const values = points.map((point) => point.equity);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || Math.max(0.0001, max * 0.001);
  const width = 760;
  const height = 200;
  const padding = 12;
  const path = points
    .map((point, index) => {
      const x = padding + (index / (points.length - 1)) * (width - padding * 2);
      const y = height - padding - ((point.equity - min) / span) * (height - padding * 2);
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
  return (
    <div className="equity-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Backtest trade sequence">
        <polyline points={path} fill="none" stroke="var(--accent)" strokeWidth="2.5" />
      </svg>
      <div className="equity-meta">
        <span>Worst equity {min.toFixed(4)}×</span>
        <span>Best equity {max.toFixed(4)}×</span>
        <span>Final {points[points.length - 1].equity.toFixed(4)}×</span>
      </div>
    </div>
  );
}

export function Backtesting() {
  const { data, error, loading, reload } = useApi<PredictionsResponse>(
    "/api/intelligence/predictions",
  );

  if (loading && !data) return <div className="page-state">Loading the backtest…</div>;
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the backtest.</strong>
        <span>{error ?? "Unknown API error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }

  const model = data.model;
  const holdout = (model?.metrics.holdout ?? {}) as Record<string, unknown>;
  const backtest = (holdout.backtest ?? {}) as Record<string, unknown>;
  const curve = (backtest.equity_curve ?? []) as BacktestPoint[];
  const trades = (backtest.trades ?? []) as BacktestTrade[];

  if (!model) {
    return (
      <div className="stack">
        <div className="page-heading">
          <div>
            <div className="eyebrow">BACKTESTING · PHASE 10</div>
            <h1>No model to evaluate</h1>
            <p className="muted">Train the baseline first; the event study is computed on its holdout.</p>
          </div>
        </div>
        <section className="card placeholder-card">
          <div className="placeholder-mark">B</div>
          <h2>Run training</h2>
          <code>.\.venv\Scripts\python.exe -m nexus.cli train</code>
          <p>The backtest uses only out-of-sample probabilities and configured costs.</p>
        </section>
      </div>
    );
  }

  const tradeCount = Number(backtest.trade_count ?? 0);

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">BACKTESTING · PHASE 10</div>
          <h1>Cost-aware holdout event study</h1>
          <p className="muted">
            Long-only trades above the model gate, one at a time per asset, non-overlapping over the
            eight-candle horizon. Fees and slippage are deducted on both sides.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">{model.version}</span>
          <Link className="button secondary" to="/model-lab">Model lab →</Link>
        </div>
      </div>

      {!tradeCount ? (
        <section className="card">
          <div className="empty-state">
            No holdout trade cleared the {model.threshold.toFixed(2)} probability gate. That is a
            legitimate no-trade result; do not lower the gate just to manufacture trades.
          </div>
        </section>
      ) : (
        <>
          <div className="stat-grid">
            <StatCard
              label="Trade count"
              value={tradeCount.toLocaleString()}
              hint={`${String(backtest.holding_hours ?? 8)}-hour horizon`}
            />
            <StatCard
              label="Total return"
              value={formatPercent(numberFrom(backtest, "total_return_pct"), 2)}
              hint="Compounded trade sequence"
              tone={(numberFrom(backtest, "total_return_pct") ?? 0) >= 0 ? "positive" : "negative"}
            />
            <StatCard
              label="Win rate"
              value={formatPercent((numberFrom(backtest, "win_rate") ?? 0) * 100, 1)}
              hint={`Cost ${Number(backtest.cost_pct ?? 0).toFixed(2)}% round trip`}
            />
            <StatCard
              label="Max drawdown"
              value={formatPercent(numberFrom(backtest, "max_drawdown_pct"), 2)}
              hint="Trade-sequence drawdown"
              tone="negative"
            />
          </div>

          <section className="card">
            <div className="card-heading">
              <div>
                <div className="eyebrow">SEQUENCE</div>
                <h2>Compounded trade outcome</h2>
              </div>
              <StatusBadge
                label={backtest.profit_factor ? `PF ${Number(backtest.profit_factor).toFixed(2)}` : "PF —"}
                tone={(numberFrom(backtest, "total_return_pct") ?? 0) >= 0 ? "green" : "red"}
              />
            </div>
            <BacktestCurve points={curve} />
            <p className="footnote">{String(backtest.note ?? "")}</p>
          </section>

          <section className="card">
            <div className="card-heading">
              <div>
                <div className="eyebrow">RECENT TRADES</div>
                <h2>Last {trades.length} entries</h2>
              </div>
              <span className="muted">
                Average net {formatPercent(numberFrom(backtest, "average_net_return_pct"), 3)}
              </span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Asset</th>
                    <th>Opened</th>
                    <th>P(long)</th>
                    <th>Gross</th>
                    <th>Net</th>
                    <th>Outcome</th>
                  </tr>
                </thead>
                <tbody>
                  {[...trades].reverse().map((trade) => (
                    <tr key={`${trade.asset}-${trade.open_time}`}>
                      <td><strong>{trade.asset}</strong></td>
                      <td>{formatTime(trade.open_time)}</td>
                      <td className="numeric">{formatPercent(trade.probability * 100, 1)}</td>
                      <td className="numeric">{formatPercent(trade.gross_return * 100, 3)}</td>
                      <td className={`numeric ${trade.net_return >= 0 ? "positive" : "negative"}`}>
                        {formatPercent(trade.net_return * 100, 3)}
                      </td>
                      <td>
                        <StatusBadge label={trade.win ? "Win" : "Loss"} tone={trade.win ? "green" : "red"} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">METHODOLOGY</div>
            <h2>What this test does and does not prove</h2>
          </div>
        </div>
        <ul className="warning-list">
          <li>Triple-barrier labels: upper barrier touched first is a win; lower barrier or expiry is a loss.</li>
          <li>Holdout is chronological, never shuffled. Walk-forward folds are expanding windows.</li>
          <li>Trades from different assets can overlap in time, so the curve is a sequence estimate, not a portfolio.</li>
          <li>Funding, liquidation, and market impact are not modelled; size is a separate risk-engine decision.</li>
          <li>A weak AUC near 0.60 is a research baseline, not a deployable edge.</li>
        </ul>
      </section>
    </div>
  );
}
