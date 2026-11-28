import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type {
  DerivativesResponse,
  MacroResponse,
  NewsIntelligenceResponse,
  OnchainResponse,
  SystemHealth,
  TechnicalIntelligenceResponse,
} from "../types";
import { EngineCard } from "../components/EngineCard";
import { StatusBadge, toneForBias, toneForTrend } from "../components/StatusBadge";
import { formatCompact, formatPercent, formatPrice, formatScore, formatTime, titleCase } from "../format";

export function Intelligence() {
  const health = useApi<SystemHealth>("/api/health");
  const derivatives = useApi<DerivativesResponse>("/api/intelligence/derivatives");
  const news = useApi<NewsIntelligenceResponse>("/api/intelligence/news");
  const technical = useApi<TechnicalIntelligenceResponse>("/api/intelligence/technical");
  const onchain = useApi<OnchainResponse>("/api/intelligence/onchain");
  const macro = useApi<MacroResponse>("/api/intelligence/macro");

  const engines = health.data?.engines ?? [];
  const avgFunding = derivatives.data?.average_funding;

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">INTELLIGENCE</div>
          <h1>Engine and execution status</h1>
          <p className="muted">
            Intelligence, decision, execution, and integration status across the workspace.
            Social remains deferred until after the Phase 15 gate.
          </p>
        </div>
        <div className="heading-actions">
          <Link className="button secondary" to="/newsroom">Open Newsroom</Link>
        </div>
      </div>

      <section>
        <div className="engine-grid">
          {engines.map((engine) => <EngineCard engine={engine} key={engine.key} />)}
        </div>
      </section>

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">DERIVATIVES</div>
              <h2>Funding and positioning</h2>
            </div>
            <StatusBadge
              label={`${derivatives.data?.count ?? 0} covered`}
              tone={derivatives.data?.count ? "green" : "gray"}
              dot
            />
          </div>
          {derivatives.error ? <div className="page-state error-state">{derivatives.error}</div> : null}
          {derivatives.loading && !derivatives.data ? <div className="page-state">Loading futures data…</div> : null}
          {derivatives.data ? (
            <>
              <div className="mini-grid">
                <div className="mini-stat">
                  <span className="mini-label">Avg funding</span>
                  <strong>{avgFunding !== null && avgFunding !== undefined ? `${(avgFunding * 100).toFixed(4)}%` : "—"}</strong>
                </div>
                <div className="mini-stat">
                  <span className="mini-label">Long-heavy</span>
                  <strong>{derivatives.data.long_short_breadth}</strong>
                </div>
                <div className="mini-stat">
                  <span className="mini-label">Source</span>
                  <strong>Binance</strong>
                </div>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Asset</th><th>Funding</th><th>Open interest</th><th>Long/short</th><th>Taker</th></tr>
                  </thead>
                  <tbody>
                    {derivatives.data.rows.slice(0, 12).map((row) => (
                      <tr key={row.symbol}>
                        <td>{row.symbol}</td>
                        <td className={row.funding_rate > 0 ? "positive numeric" : row.funding_rate < 0 ? "negative numeric" : "numeric"}>
                          {(row.funding_rate * 100).toFixed(4)}%
                        </td>
                        <td className="numeric">{formatCompact(row.open_interest)}</td>
                        <td className="numeric">{row.long_short_ratio.toFixed(2)}</td>
                        <td className="numeric">{row.taker_buy_sell_ratio.toFixed(2)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="footnote">Funding is per settlement interval, not annualised. Open interest is in contracts.</div>
            </>
          ) : null}
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">NEWS</div>
              <h2>Event flow</h2>
            </div>
            <Link className="text-link" to="/newsroom">All events →</Link>
          </div>
          {news.data ? (
            <>
              <div className="mini-grid">
                <div className="mini-stat"><span className="mini-label">Events</span><strong>{news.data.total}</strong></div>
                <div className="mini-stat"><span className="mini-label">High impact</span><strong>{news.data.high_impact}</strong></div>
                <div className="mini-stat"><span className="mini-label">Sources</span><strong>Free RSS</strong></div>
              </div>
              <div className="compact-news-list">
                {news.data.latest.slice(0, 6).map((row) => (
                  <Link className="compact-news-row" to="/newsroom" key={row.event_id}>
                    <div>
                      <div className="news-source">{row.source} · {formatTime(row.published_at)}</div>
                      <div className="news-title">{row.title}</div>
                    </div>
                    <StatusBadge label={titleCase(row.direction)} tone={toneForBias(row.direction)} />
                  </Link>
                ))}
              </div>
            </>
          ) : (
            <div className="page-state">Loading news intelligence…</div>
          )}
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">ON-CHAIN</div>
            <h2>Free coverage: BTC and ETH</h2>
          </div>
          <StatusBadge
            label={`${onchain.data?.count ?? 0} metrics`}
            tone={onchain.data?.count ? "green" : "gray"}
            dot
          />
        </div>
        {onchain.error ? <div className="page-state error-state">{onchain.error}</div> : null}
        {onchain.data?.rows.length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Asset</th><th>Metric</th><th>Value</th><th>Unit</th><th>Provider</th></tr></thead>
              <tbody>
                {onchain.data.rows.map((row) => (
                  <tr key={`${row.asset}-${row.metric}`}>
                    <td>{row.asset}</td>
                    <td>{row.metric.replace(/_/g, " ")}</td>
                    <td className="numeric">
                      {row.metric === "tx_volume_usd"
                        ? `$${formatCompact(row.value)}`
                        : row.metric === "mempool_size"
                          ? formatCompact(row.value)
                          : formatPrice(row.value)}
                    </td>
                    <td>{row.unit}</td>
                    <td className="muted">{row.provider}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            No on-chain metrics yet. Run <code>python -m nexus.cli onchain</code>.
          </div>
        )}
        <div className="footnote">
          Only BTC and ETH are covered by free providers. Missing chains are marked
          unavailable rather than filled with estimates.
        </div>
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">MACRO</div>
            <h2>Risk regime proxies</h2>
          </div>
          <StatusBadge
            label={macro.data?.regime ?? "unknown"}
            tone={macro.data?.regime === "risk-on" ? "green" : macro.data?.regime === "risk-off" ? "red" : "gray"}
            dot
          />
        </div>
        {macro.data?.rows.length ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Series</th><th>Value</th><th>1d change</th><th>Unit</th><th>Provider</th></tr></thead>
              <tbody>
                {macro.data.rows.map((row) => (
                  <tr key={row.series_id}>
                    <td>{row.name}</td>
                    <td className="numeric">{row.value.toFixed(2)}</td>
                    <td className={row.change_1d_pct < 0 ? "negative numeric" : "positive numeric"}>
                      {formatPercent(row.change_1d_pct)}
                    </td>
                    <td>{row.unit}</td>
                    <td className="muted">{row.provider}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state">
            No macro proxies yet. Run <code>python -m nexus.cli macro</code>.
          </div>
        )}
        <div className="footnote">
          DXY, S&amp;P 500, and US 10Y are free Yahoo Finance chart proxies. They are
          context, not causal signals.
        </div>
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">TECHNICAL</div>
            <h2>Strongest and weakest setups</h2>
          </div>
          <Link className="text-link" to="/markets">All markets →</Link>
        </div>
        {technical.data ? (
          <div className="two-column">
            <div className="table-wrap">
              <table>
                <thead><tr><th>Strong</th><th>Score</th><th>Trend</th><th>Price</th></tr></thead>
                <tbody>
                  {technical.data.top_opportunities.slice(0, 5).map((row) => (
                    <tr key={row.symbol}>
                      <td>{row.symbol}</td>
                      <td className="numeric">{formatScore(row.technical_score)}</td>
                      <td><StatusBadge label={titleCase(row.trend_regime)} tone={toneForTrend(row.trend_regime)} /></td>
                      <td className="numeric">{formatPrice(row.price)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Weak</th><th>Score</th><th>Trend</th><th>24h</th></tr></thead>
                <tbody>
                  {technical.data.weak_assets.slice(0, 5).map((row) => (
                    <tr key={row.symbol}>
                      <td>{row.symbol}</td>
                      <td className="numeric">{formatScore(row.technical_score)}</td>
                      <td><StatusBadge label={titleCase(row.trend_regime)} tone={toneForTrend(row.trend_regime)} /></td>
                      <td className="numeric">{formatPercent(row.change_24h_pct)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : (
          <div className="page-state">Loading technical intelligence…</div>
        )}
      </section>
    </div>
  );
}
