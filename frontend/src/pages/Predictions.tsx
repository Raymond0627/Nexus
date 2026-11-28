import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { DirectionalResponse } from "../types";
import { StatCard } from "../components/StatCard";
import { StatusBadge, toneForBias } from "../components/StatusBadge";
import { formatPercent, formatTime, titleCase } from "../format";

type DirectionFilter = "all" | "long" | "short" | "neutral";

function numberMetric(metrics: Record<string, unknown>, key: string): number | null {
  const value = metrics[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function classMetric(
  metrics: Record<string, unknown>,
  group: string,
  key: string,
): number | null {
  const bucket = metrics[group];
  if (!bucket || typeof bucket !== "object") return null;
  const value = (bucket as Record<string, unknown>)[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export function Predictions() {
  const { data, error, loading, reload } = useApi<DirectionalResponse>(
    "/api/intelligence/directional",
    undefined,
    { ttlMs: 10_000, refreshMs: 30_000 },
  );
  const [filter, setFilter] = useState<DirectionFilter>("all");

  const counts = useMemo(() => {
    const source = data?.rows ?? [];
    return {
      all: source.length,
      long: source.filter((row) => row.direction === "long").length,
      short: source.filter((row) => row.direction === "short").length,
      neutral: source.filter((row) => row.direction === "neutral").length,
    };
  }, [data]);

  const rows = useMemo(() => {
    const source = data?.rows ?? [];
    const filtered =
      filter === "all" ? source : source.filter((row) => row.direction === filter);
    return [...filtered].sort((left, right) => right.confidence - left.confidence);
  }, [data, filter]);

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
            <h1>No 3-class model yet</h1>
            <p className="muted">
              Train the symmetric long/short/neutral model from the stored 1m candles.
            </p>
          </div>
        </div>
        <section className="card placeholder-card">
          <div className="placeholder-mark">3</div>
          <h2>Run the directional training command</h2>
          <code>python -m nexus.cli train-directional --horizon 15 --barrier 0.003</code>
          <p>The holdout metrics and latest long/short probabilities are written to the model run.</p>
        </section>
      </div>
    );
  }

  const metrics = data.model.metrics;
  const accuracy = numberMetric(metrics, "accuracy");
  const logLoss = numberMetric(metrics, "log_loss");
  const precisionLong = classMetric(metrics, "precision", "long");
  const precisionShort = classMetric(metrics, "precision", "short");
  const recallLong = classMetric(metrics, "recall", "long");
  const recallShort = classMetric(metrics, "recall", "short");
  const recallNeutral = classMetric(metrics, "recall", "neutral");

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">AI PREDICTIONS · PHASE 10</div>
          <h1>Long / short probability, not certainty</h1>
          <p className="muted">
            Symmetric 3-class XGBoost on 1m candles. Direction is the highest probability;
            it is a model output, not a guarantee. Modest accuracy is expected at this horizon.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">
            {data.model.version} · {formatTime(data.model.created_at)}
          </span>
          <button className="button secondary" onClick={() => void reload()}>
            Refresh
          </button>
        </div>
      </div>

      <div className="stat-grid">
        <StatCard
          label="Holdout accuracy"
          value={accuracy !== null ? `${(accuracy * 100).toFixed(1)}%` : "—"}
          hint={`${data.model.test_rows.toLocaleString()} holdout rows`}
        />
        <StatCard
          label="Log loss"
          value={logLoss !== null ? logLoss.toFixed(3) : "—"}
          hint="Lower is better"
        />
        <StatCard
          label="Long / short precision"
          value={`${precisionLong !== null ? (precisionLong * 100).toFixed(0) : "—"}% / ${
            precisionShort !== null ? (precisionShort * 100).toFixed(0) : "—"
          }%`}
          hint={`Recall ${recallLong !== null ? (recallLong * 100).toFixed(0) : "—"}% / ${
            recallShort !== null ? (recallShort * 100).toFixed(0) : "—"
          }%`}
        />
        <StatCard
          label="Training rows"
          value={data.model.train_rows.toLocaleString()}
          hint={`${data.model.horizon_candles} candles · ${(data.model.barrier_pct * 100).toFixed(1)}% barrier`}
        />
      </div>

      <section className="card">
        <div className="toolbar">
          <div>
            <div className="eyebrow">LATEST 3-CLASS PREDICTIONS</div>
            <h2>{rows.length} assets shown</h2>
          </div>
          <div className="button-row">
            {(["all", "long", "short", "neutral"] as const).map((value) => (
              <button
                key={value}
                className={`button ${filter === value ? "active-filter" : "secondary"}`}
                onClick={() => setFilter(value)}
              >
                {titleCase(value)} ({counts[value]})
              </button>
            ))}
          </div>
          <Link className="text-link" to="/bots">
            Open Bot Lab →
          </Link>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>P(long)</th>
                <th>P(short)</th>
                <th>P(neutral)</th>
                <th>Model side</th>
                <th>Confidence</th>
                <th>Feature time</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const best = Math.max(row.p_long, row.p_short, row.p_neutral);
                return (
                  <tr key={row.asset}>
                    <td>
                      <Link
                        className="asset-symbol"
                        to={`/asset?symbol=${encodeURIComponent(`${row.asset}/USDT`)}`}
                      >
                        {row.asset}/USDT
                      </Link>
                    </td>
                    <td className={`numeric ${row.p_long === best ? "positive" : ""}`}>
                      {formatPercent(row.p_long * 100, 1)}
                    </td>
                    <td className={`numeric ${row.p_short === best ? "negative" : ""}`}>
                      {formatPercent(row.p_short * 100, 1)}
                    </td>
                    <td className="numeric">{formatPercent(row.p_neutral * 100, 1)}</td>
                    <td>
                      <StatusBadge
                        label={titleCase(row.direction)}
                        tone={toneForBias(row.direction)}
                      />
                    </td>
                    <td className="numeric">{formatPercent(row.confidence * 100, 1)}</td>
                    <td>{formatTime(row.feature_timestamp)}</td>
                  </tr>
                );
              })}
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={7}>
                    <div className="empty-state">
                      No assets in this direction. That is a valid no-trade outcome.
                    </div>
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="footnote">
          Model {data.model.version} · dataset {data.model.dataset_version} · direction is
          argmax(P(long), P(short), P(neutral)) with a 0.40 floor. Low precision means the model
          should be combined with technical, news, and risk filters — not traded alone.
        </div>
      </section>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">EVALUATION</div>
            <h2>Chronological holdout by class</h2>
          </div>
          <span className="muted">
            {formatTime((data.model.metrics.holdout_start as string | undefined) ?? null)} →{" "}
            {formatTime((data.model.metrics.holdout_end as string | undefined) ?? null)}
          </span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Class</th>
                <th>Precision</th>
                <th>Recall</th>
              </tr>
            </thead>
            <tbody>
              {[
                ["Short", classMetric(metrics, "precision", "short"), classMetric(metrics, "recall", "short")],
                ["Neutral", classMetric(metrics, "precision", "neutral"), classMetric(metrics, "recall", "neutral")],
                ["Long", classMetric(metrics, "precision", "long"), classMetric(metrics, "recall", "long")],
              ].map(([label, precision, recall]) => (
                <tr key={String(label)}>
                  <td>
                    <strong>{label}</strong>
                  </td>
                  <td className="numeric">
                    {typeof precision === "number" ? `${(precision * 100).toFixed(1)}%` : "—"}
                  </td>
                  <td className="numeric">
                    {typeof recall === "number" ? `${(recall * 100).toFixed(1)}%` : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="footnote">
          Neutral recall {recallNeutral !== null ? `${(recallNeutral * 100).toFixed(1)}%` : "—"}.
          The 3-class model is a research input; the selective bots require additional confirmation.
        </div>
      </section>
    </div>
  );
}
