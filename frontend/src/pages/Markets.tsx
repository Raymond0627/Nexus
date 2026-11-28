import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { MarketsResponse } from "../types";
import {
  StatusBadge,
  toneForBias,
  toneForTrend,
  toneForVolatility,
} from "../components/StatusBadge";
import {
  formatBps,
  formatCompact,
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
  titleCase,
} from "../format";

const REGIMES = ["all", "bull", "bear", "sideways"] as const;

export function Markets() {
  const { data, error, loading, reload } = useApi<MarketsResponse>("/api/markets");
  const [search, setSearch] = useState("");
  const [regime, setRegime] = useState<(typeof REGIMES)[number]>("all");

  const rows = useMemo(() => {
    const source = data?.rows ?? [];
    const query = search.trim().toUpperCase();
    return source.filter((row) => {
      if (regime !== "all" && row.trend_regime !== regime) return false;
      if (!query) return true;
      return row.symbol.toUpperCase().includes(query) || row.base.toUpperCase().includes(query);
    });
  }, [data, search, regime]);

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">MARKETS</div>
          <h1>Liquid universe</h1>
          <p className="muted">
            Top Binance USDT spot pairs by 24h quote volume, filtered for spread and
            tradability. Technical regimes are computed from stored candles.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">{data ? `${data.count} assets · ${formatTime(data.as_of)}` : "Loading"}</span>
          <button className="button secondary" onClick={() => void reload()}>
            Refresh
          </button>
        </div>
      </div>

      <section className="card">
        <div className="toolbar">
          <input
            className="search-input"
            placeholder="Search BTC, ETH, SOL…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            aria-label="Search assets"
          />
          <div className="segmented">
            {REGIMES.map((item) => (
              <button
                key={item}
                className={regime === item ? "segment active" : "segment"}
                onClick={() => setRegime(item)}
              >
                {titleCase(item)}
              </button>
            ))}
          </div>
          <span className="muted toolbar-count">{rows.length} shown</span>
        </div>

        {error ? (
          <div className="page-state error-state">
            <strong>Could not load markets.</strong>
            <span>{error}</span>
            <button onClick={() => void reload()}>Retry</button>
          </div>
        ) : null}

        {loading && !data ? (
          <div className="page-state">Loading market rows…</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Asset</th>
                  <th>Price</th>
                  <th>24h</th>
                  <th>24h volume</th>
                  <th>Spread</th>
                  <th>Trend</th>
                  <th>Volatility</th>
                  <th>Score</th>
                  <th>Bias</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.symbol}>
                    <td className="muted">{row.rank}</td>
                    <td>
                      <Link to={`/asset?symbol=${encodeURIComponent(row.symbol)}`} className="asset-link">
                        <span className="asset-symbol">{row.symbol}</span>
                        <span className="asset-rank">{row.exchange}</span>
                      </Link>
                    </td>
                    <td className="numeric">{formatPrice(row.price)}</td>
                    <td className={row.change_24h_pct !== null && row.change_24h_pct < 0 ? "negative numeric" : "positive numeric"}>
                      {formatPercent(row.change_24h_pct)}
                    </td>
                    <td className="numeric">{formatCompact(row.quote_volume)}</td>
                    <td className="numeric">{formatBps(row.spread_bps)}</td>
                    <td><StatusBadge label={titleCase(row.trend_regime)} tone={toneForTrend(row.trend_regime)} /></td>
                    <td><StatusBadge label={titleCase(row.volatility_regime)} tone={toneForVolatility(row.volatility_regime)} /></td>
                    <td className="numeric score-cell">{formatScore(row.technical_score)}</td>
                    <td><StatusBadge label={titleCase(row.bias)} tone={toneForBias(row.bias)} /></td>
                  </tr>
                ))}
                {rows.length === 0 && !loading ? (
                  <tr>
                    <td colSpan={10}>
                      <div className="empty-state">No assets match the current filter.</div>
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="footnote">
        Assets without candles show a price from the latest ticker but no technical regime.
        Download data for full coverage.
      </div>
    </div>
  );
}
