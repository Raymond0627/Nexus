import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { PredictionsResponse } from "../types";
import { StatCard } from "../components/StatCard";
import { formatPercent, formatTime } from "../format";

interface FeatureImportance {
  feature: string;
  importance: number;
}

interface WalkForwardFold {
  fold?: number;
  roc_auc?: number;
  brier?: number;
  accuracy?: number;
  precision?: number;
  recall?: number;
  train_rows?: number;
  test_rows?: number;
}

function numberFrom(record: Record<string, unknown>, key: string): number | null {
  const value = record[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function ModelLab() {
  const { data, error, loading, reload } = useApi<PredictionsResponse>(
    "/api/intelligence/predictions",
  );

  if (loading && !data) return <div className="page-state">Loading the model registry…</div>;
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the model registry.</strong>
        <span>{error ?? "Unknown API error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }
  if (!data.model) {
    return (
      <div className="stack">
        <div className="page-heading">
          <div>
            <div className="eyebrow">MODEL LAB · PHASE 10</div>
            <h1>No model registered</h1>
            <p className="muted">Train the chronological XGBoost baseline to populate this lab.</p>
          </div>
        </div>
        <section className="card placeholder-card">
          <div className="placeholder-mark">M</div>
          <h2>Train the first model</h2>
          <code>.\.venv\Scripts\python.exe -m nexus.cli train</code>
          <p>Adds a versioned artifact, holdout metrics, calibration, and 44 predictions.</p>
        </section>
      </div>
    );
  }

  const model = data.model;
  const holdout = (model.metrics.holdout ?? {}) as Record<string, unknown>;
  const walkForward = (model.metrics.walk_forward ?? {}) as Record<string, unknown>;
  const importances = (model.metrics.feature_importance ?? []) as FeatureImportance[];
  const backtest = (holdout.backtest ?? {}) as Record<string, unknown>;
  const folds = (walkForward.folds ?? []) as WalkForwardFold[];
  const maxImportance = Math.max(...importances.map((item) => item.importance), 0.0001);

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">MODEL LAB · PHASE 10</div>
          <h1>{model.version}</h1>
          <p className="muted">
            Chronological holdout, walk-forward evaluation, calibration, and a cost-aware event
            study. Metrics are evidence, not a promise of returns.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">Trained {formatTime(model.created_at)}</span>
          <Link className="button secondary" to="/backtesting">Open backtest →</Link>
        </div>
      </div>

      <div className="stat-grid">
        <StatCard
          label="ROC AUC"
          value={numberFrom(holdout, "roc_auc")?.toFixed(3) ?? "—"}
          hint="Chronological holdout"
        />
        <StatCard
          label="Brier score"
          value={numberFrom(holdout, "brier")?.toFixed(3) ?? "—"}
          hint="Lower is better"
        />
        <StatCard
          label="Precision / recall"
          value={`${numberFrom(holdout, "precision")?.toFixed(2) ?? "—"} / ${
            numberFrom(holdout, "recall")?.toFixed(2) ?? "—"
          }`}
          hint={`Probability gate ${model.threshold.toFixed(2)}`}
        />
        <StatCard
          label="Features"
          value={model.feature_count}
          hint={`${model.train_rows.toLocaleString()} train · ${model.test_rows.toLocaleString()} test`}
        />
      </div>

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">FEATURE IMPORTANCE</div>
              <h2>What drives the score</h2>
            </div>
          </div>
          <div className="importance-list">
            {importances.map((item) => (
              <div className="importance-row" key={item.feature}>
                <span className="importance-label">{item.feature}</span>
                <div className="importance-track">
                  <span style={{ width: `${(item.importance / maxImportance) * 100}%` }} />
                </div>
                <span className="importance-value">{item.importance.toFixed(3)}</span>
              </div>
            ))}
            {importances.length === 0 ? (
              <div className="empty-state">Retrain to populate feature importance.</div>
            ) : null}
          </div>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">CALIBRATION</div>
              <h2>Predicted vs observed</h2>
            </div>
          </div>
          {model.calibration.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Predicted</th>
                    <th>Observed</th>
                    <th>Gap</th>
                  </tr>
                </thead>
                <tbody>
                  {model.calibration.map((bin, index) => {
                    const predicted = Number(bin.mean_predicted ?? 0);
                    const observed = Number(bin.fraction_positive ?? 0);
                    return (
                      <tr key={`${predicted}-${index}`}>
                        <td className="numeric">{formatPercent(predicted * 100, 1)}</td>
                        <td className="numeric">{formatPercent(observed * 100, 1)}</td>
                        <td className="numeric">
                          {formatPercent((observed - predicted) * 100, 1)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">Not enough holdout variation to calibrate.</div>
          )}
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">WALK-FORWARD</div>
            <h2>Expanding chronological folds</h2>
          </div>
          <span className="muted">
            Mean AUC {numberFrom(walkForward, "mean_roc_auc")?.toFixed(3) ?? "—"} · mean Brier{" "}
            {numberFrom(walkForward, "mean_brier")?.toFixed(3) ?? "—"}
          </span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Fold</th>
                <th>Train rows</th>
                <th>Test rows</th>
                <th>AUC</th>
                <th>Brier</th>
                <th>Accuracy</th>
                <th>Precision</th>
                <th>Recall</th>
              </tr>
            </thead>
            <tbody>
              {folds.map((fold, index) => (
                <tr key={fold.fold ?? index}>
                  <td>{fold.fold ?? index + 1}</td>
                  <td className="numeric">{fold.train_rows?.toLocaleString() ?? "—"}</td>
                  <td className="numeric">{fold.test_rows?.toLocaleString() ?? "—"}</td>
                  <td className="numeric">{fold.roc_auc?.toFixed(3) ?? "—"}</td>
                  <td className="numeric">{fold.brier?.toFixed(3) ?? "—"}</td>
                  <td className="numeric">{fold.accuracy?.toFixed(3) ?? "—"}</td>
                  <td className="numeric">{fold.precision?.toFixed(3) ?? "—"}</td>
                  <td className="numeric">{fold.recall?.toFixed(3) ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="footnote">
          Event study: {Number(backtest.trade_count ?? 0)} trades · win rate{" "}
          {formatPercent(Number(backtest.win_rate ?? 0) * 100, 1)} · cost{" "}
          {Number(backtest.cost_pct ?? 0).toFixed(2)}% per round trip.
        </div>
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">FEATURE SET</div>
            <h2>{model.feature_count} versioned inputs</h2>
          </div>
          <span className="muted">Dataset {model.dataset_version}</span>
        </div>
        <div className="chip-list">
          {model.features.map((feature) => (
            <span className="chip" key={feature}>{feature}</span>
          ))}
        </div>
      </section>
    </div>
  );
}
