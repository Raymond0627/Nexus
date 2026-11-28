import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { PredictionsResponse } from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge, toneForBias } from "../components/StatusBadge";
import { formatPercent, formatTime, titleCase } from "../format";

function metricNumber(metrics: Record<string, unknown>, key: string): number | null {
  const value = metrics[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function Predictions() {
  const { data, error, loading, reload } = useApi<PredictionsResponse>("/api/intelligence/predictions");
  const [longOnly, setLongOnly] = useState(true);

  const rows = useMemo(() => {
    const source = data?.rows ?? [];
    return longOnly ? source.filter((row) => row.side === "long") : source;
  }, [data, longOnly]);

  if (loading && !data) return <div className="page-state">Loading predictions…</div>;
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load predictions.</strong>
        <span>{error ?? "Unknown error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }

  if (!data.model) {
    return (
      <div className="stack">
        <div className="page-heading">
          <div>
            <div className="eyebrow">AI PREDICTIONS · PHASE 10</div>
            <h1>No trained model yet</h1>
            <p className="muted">Train the first chronological XGBoost baseline from the stored features.</p>
          </div>
        </div>
        <section className="card placeholder-card">
          <div className="placeholder-mark">X</div>
          <h2>Run the training command</h2>
          <code>python -m nexus.cli train</code>
          <p>Walk-forward evaluation and a holdout Brier score are written to the model run.</p>
        </section>
      </div>
    );
  }

  const metrics = data.model.metrics.holdout as Record<string, unknown> | undefined;
  const auc = metricNumber(metrics ?? {}, "roc_auc");
  const brier = metricNumber(metrics ?? {}, "brier");
  const precision = metricNumber(metrics ?? {}, "precision");
  const recall = metricNumber(metrics ?? {}, "recall");

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">AI PREDICTIONS · PHASE 10</div>
          <h1>Long probability, not certainty</h1>
          <p className="muted">
            XGBoost triple-barrier baseline. Probabilities are model outputs, not calibrated
            certainties; the threshold is a conservative no-trade gate.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">{data.model.version} · {formatTime(data.model.created_at)}</span>
          <button className="button secondary" onClick={() => void reload()}>Refresh</button>
        </div>
      </div>

      <div className="stat-grid">
        <StatCard label="ROC AUC (holdout)" value={auc !== null ? auc.toFixed(3) : "—"} hint="Chronological holdout" />
        <StatCard label="Brier score" value={brier !== null ? brier.toFixed(3) : "—"} hint="Lower is better" />
        <StatCard label="Precision / recall" value={`${precision !== null ? precision.toFixed(2) : "—"} / ${recall !== null ? recall.toFixed(2) : "—"}`} hint={`Threshold ${data.model.threshold.toFixed(2)}`} />
        <StatCard label="Training rows" value={data.model.train_rows.toLocaleString()} hint={`${data.model.test_rows.toLocaleString()} holdout rows`} />
      </div>

      <section className="card">
        <div className="toolbar">
          <div>
            <div className="eyebrow">LATEST PREDICTIONS</div>
            <h2>{rows.length} assets above the gate</h2>
          </div>
          <button className={`button ${longOnly ? "active-filter" : "secondary"}`} onClick={() => setLongOnly((value) => !value)}>
            Long only
          </button>
          <Link className="text-link" to="/markets">View markets →</Link>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Asset</th><th>Probability</th><th>Side</th><th>Horizon</th><th>Feature time</th></tr></thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.asset}>
                  <td><Link className="asset-symbol" to={`/asset?symbol=${encodeURIComponent(`${row.asset}/USDT`)}`}>{row.asset}/USDT</Link></td>
                  <td className="numeric">{formatPercent(row.probability * 100, 1)}</td>
                  <td><StatusBadge label={titleCase(row.side)} tone={toneForBias(row.side)} /></td>
                  <td>{row.horizon}</td>
                  <td>{formatTime(row.feature_timestamp)}</td>
                </tr>
              ))}
              {rows.length === 0 ? (
                <tr><td colSpan={5}><div className="empty-state">No assets above the threshold. That is a valid no-trade outcome.</div></td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="footnote">
          Model: {data.model.model_type} · dataset {data.model.dataset_version} · features {String(data.model.metrics.holdout ? "30" : "—")}.
          Low recall means the model is intentionally selective; it is not a profitability claim.
        </div>
      </section>

      <section className="card">
        <div className="card-heading"><div><div className="eyebrow">EVALUATION</div><h2>Walk-forward and holdout</h2></div></div>
        <pre className="json-block">{JSON.stringify(data.model.metrics, null, 2)}</pre>
      </section>
    </div>
  );
}
