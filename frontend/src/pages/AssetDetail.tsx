import { Link, useSearchParams } from "react-router-dom";
import { useState } from "react";
import { useApi } from "../hooks/useApi";
import type { AssetDetailResponse, CandlesResponse } from "../types";
import { PriceChart } from "../components/PriceChart";
import { StatusBadge, toneForBias, toneForTrend, toneForVolatility } from "../components/StatusBadge";
import {
  formatBps,
  formatCompact,
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
  titleCase,
} from "../format";

export function AssetDetail() {
  const [params] = useSearchParams();
  const symbol = (params.get("symbol") ?? "").toUpperCase();
  const [timeframe, setTimeframe] = useState("1h");

  const detail = useApi<AssetDetailResponse>("/api/assets/detail", { symbol });
  const candles = useApi<CandlesResponse>("/api/assets/candles", {
    symbol,
    timeframe,
    limit: 400,
  });

  if (!symbol) {
    return (
      <div className="page-state">
        No asset selected. <Link to="/markets">Return to markets</Link>.
      </div>
    );
  }
  if (detail.loading && !detail.data) {
    return <div className="page-state">Loading {symbol}…</div>;
  }
  if (detail.error || !detail.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load {symbol}.</strong>
        <span>{detail.error ?? "Unknown API error"}</span>
        <Link className="button secondary" to="/markets">Back to markets</Link>
      </div>
    );
  }

  const asset = detail.data;
  const summary = asset.summary;
  const score = summary.technical_score;
  const scoreWidth = score === null ? 0 : ((score + 1) / 2) * 100;
  const scoreTone = score === null ? "gray" : score > 0 ? "green" : score < 0 ? "red" : "amber";
  const priceChange = asset.snapshot?.change_24h_pct ?? summary.change_24h_pct;
  const lastPrice = asset.snapshot?.last_price ?? summary.price;

  const read = [
    `Price is in a ${summary.trend_regime} regime on the 1h timeframe.`,
    summary.rsi_14 !== null ? `RSI(14) is ${summary.rsi_14.toFixed(1)}.` : null,
    summary.adx_14 !== null ? `ADX(14) is ${summary.adx_14.toFixed(1)}.` : null,
    summary.atr_pct !== null ? `ATR is ${(summary.atr_pct * 100).toFixed(2)}% of price.` : null,
  ].filter(Boolean);

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">ASSET DETAIL</div>
          <h1>{asset.symbol}</h1>
          <p className="muted">
            Rank #{asset.rank} on {asset.exchange} · {asset.liquidity_status} liquidity ·
            technical intelligence only
          </p>
        </div>
        <div className="heading-actions">
          <Link className="button secondary" to="/markets">← Markets</Link>
        </div>
      </div>

      <section className="card asset-hero">
        <div>
          <div className="asset-price">{formatPrice(lastPrice)}</div>
          <div className={priceChange !== null && priceChange < 0 ? "negative" : "positive"}>
            {formatPercent(priceChange)} <span className="muted">24h</span>
          </div>
        </div>
        <div className="badge-row">
          <StatusBadge label={titleCase(summary.bias)} tone={toneForBias(summary.bias)} dot />
          <StatusBadge label={titleCase(summary.trend_regime)} tone={toneForTrend(summary.trend_regime)} />
          <StatusBadge label={titleCase(summary.volatility_regime)} tone={toneForVolatility(summary.volatility_regime)} />
          <StatusBadge label={`Score ${formatScore(score)}`} tone={scoreTone as "green" | "red" | "amber" | "gray"} />
        </div>
        <div className="hero-meta">
          <span>Last candle {formatTime(summary.last_candle)}</span>
          <span>{summary.bars} bars loaded</span>
          {asset.snapshot ? <span>Spread {formatBps(asset.snapshot.spread_bps)}</span> : null}
        </div>
      </section>

      <div className="two-column wide-left">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">PRICE & MOVING AVERAGES</div>
              <h2>{asset.symbol} · {timeframe}</h2>
            </div>
            <div className="segmented compact">
              {asset.timeframes.map((item) => (
                <button
                  key={item}
                  className={timeframe === item ? "segment active" : "segment"}
                  onClick={() => setTimeframe(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </div>
          {candles.error ? (
            <div className="page-state error-state">{candles.error}</div>
          ) : candles.loading && !candles.data ? (
            <div className="page-state">Loading chart…</div>
          ) : (
            <PriceChart points={candles.data?.points ?? []} />
          )}
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">TECHNICAL READ</div>
              <h2>What the numbers say</h2>
            </div>
          </div>
          <ul className="read-list">
            {read.map((line) => <li key={line}>{line}</li>)}
          </ul>
          <div className="read-block">
            <span className="mini-label">Contradictions</span>
            <p>No cross-engine confirmation yet. News, on-chain, derivatives, social, and macro are not connected in Phase 0–3.</p>
          </div>
          <div className="read-block">
            <span className="mini-label">What would invalidate this read</span>
            <p>A close through the 200-period EMA, a regime change, or a volatility expansion that breaks the current structure.</p>
          </div>
        </section>
      </div>

      <div className="metric-grid">
        <section className="metric-card">
          <span className="mini-label">RSI (14)</span>
          <strong>{summary.rsi_14 !== null ? summary.rsi_14.toFixed(1) : "—"}</strong>
          <div className="meter"><span style={{ width: `${Math.min(100, Math.max(0, summary.rsi_14 ?? 0))}%` }} /></div>
        </section>
        <section className="metric-card">
          <span className="mini-label">MACD histogram</span>
          <strong className={summary.macd_hist !== null && summary.macd_hist < 0 ? "negative" : "positive"}>
            {summary.macd_hist !== null ? summary.macd_hist.toFixed(4) : "—"}
          </strong>
          <span className="muted">Momentum vs. signal line</span>
        </section>
        <section className="metric-card">
          <span className="mini-label">ATR / price</span>
          <strong>{summary.atr_pct !== null ? `${(summary.atr_pct * 100).toFixed(2)}%` : "—"}</strong>
          <span className="muted">Volatility</span>
        </section>
        <section className="metric-card">
          <span className="mini-label">ADX (14)</span>
          <strong>{summary.adx_14 !== null ? summary.adx_14.toFixed(1) : "—"}</strong>
          <span className="muted">Trend strength</span>
        </section>
      </div>

      <div className="two-column">
        <section className="card score-card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">TECHNICAL SCORE</div>
              <h2>Deterministic composite</h2>
            </div>
            <span className="score-value">{formatScore(score)}</span>
          </div>
          <div className="score-track">
            <span className={`score-fill ${scoreTone}`} style={{ width: `${scoreWidth}%` }} />
          </div>
          <div className="score-labels">
            <span>Bearish</span>
            <span>Neutral</span>
            <span>Bullish</span>
          </div>
          <p className="muted">
            The score combines trend alignment, RSI, MACD, and ADX. It is not a probability
            and not a trade recommendation.
          </p>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">MARKET SNAPSHOT</div>
              <h2>Liquidity & freshness</h2>
            </div>
          </div>
          {asset.snapshot ? (
            <div className="snapshot-grid">
              <div><span className="mini-label">Bid</span><strong>{formatPrice(asset.snapshot.bid)}</strong></div>
              <div><span className="mini-label">Ask</span><strong>{formatPrice(asset.snapshot.ask)}</strong></div>
              <div><span className="mini-label">Spread</span><strong>{formatBps(asset.snapshot.spread_bps)}</strong></div>
              <div><span className="mini-label">24h volume</span><strong>{formatCompact(asset.snapshot.quote_volume)}</strong></div>
              <div><span className="mini-label">Observed</span><strong>{formatTime(asset.snapshot.observed_at)}</strong></div>
              <div><span className="mini-label">Source</span><strong>Binance public</strong></div>
            </div>
          ) : (
            <div className="empty-state">No ticker snapshot yet.</div>
          )}
        </section>
      </div>
    </div>
  );
}
