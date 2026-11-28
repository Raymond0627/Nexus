import { useApi } from "../hooks/useApi";
import type { SystemHealth as Health } from "../types";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime, titleCase } from "../format";

export function SystemHealth() {
  const { data, error, loading, reload } = useApi<Health>("/api/health");

  if (loading && !data) return <div className="page-state">Checking system health…</div>;
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Health check failed.</strong>
        <span>{error ?? "Unknown error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">SYSTEM HEALTH</div>
          <h1>Local pipeline status</h1>
          <p className="muted">Database, data freshness, providers, and intelligence engines.</p>
        </div>
        <StatusBadge label={data.status} tone={data.status === "ok" ? "green" : "amber"} dot />
      </div>

      <div className="stat-grid">
        <div className="stat-card"><span className="stat-label">Assets</span><div className="stat-value">{data.assets}</div></div>
        <div className="stat-card"><span className="stat-label">Candles</span><div className="stat-value">{data.candles.toLocaleString()}</div></div>
        <div className="stat-card"><span className="stat-label">News events</span><div className="stat-value">{data.news_events.toLocaleString()}</div></div>
        <div className="stat-card"><span className="stat-label">Last update</span><div className="stat-value small">{formatTime(data.last_update)}</div></div>
      </div>

      <div className="two-column">
        <section className="card">
          <div className="card-heading"><div><div className="eyebrow">STORAGE</div><h2>Candle coverage</h2></div></div>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Timeframe</th><th>Candles</th><th>First</th><th>Last</th></tr></thead>
              <tbody>
                {Object.entries(data.by_timeframe).map(([timeframe, item]) => (
                  <tr key={timeframe}>
                    <td>{timeframe}</td>
                    <td className="numeric">{item.count.toLocaleString()}</td>
                    <td>{formatTime(item.first)}</td>
                    <td>{formatTime(item.last)}</td>
                  </tr>
                ))}
                {Object.keys(data.by_timeframe).length === 0 ? (
                  <tr><td colSpan={4}><div className="empty-state">No candles stored yet.</div></td></tr>
                ) : null}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card">
          <div className="card-heading"><div><div className="eyebrow">PROVIDERS</div><h2>External connections</h2></div></div>
          <ul className="provider-list">
            {data.providers.map((provider) => (
              <li key={provider.name}>
                <div>
                  <strong>{provider.name}</strong>
                  <div className="muted">{provider.detail}</div>
                </div>
                <StatusBadge
                  label={provider.configured ? provider.status : "not configured"}
                  tone={provider.configured ? "green" : "amber"}
                />
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="card">
        <div className="card-heading"><div><div className="eyebrow">ENGINES</div><h2>Intelligence modules</h2></div></div>
        <div className="engine-grid">
          {data.engines.map((engine) => (
            <div className="engine-card" key={engine.key}>
              <div className="engine-card-top">
                <div><div className="engine-name">{engine.name}</div><div className="engine-phase">{engine.phase}</div></div>
                <StatusBadge label={titleCase(engine.status.replace("_", " "))} tone={engine.status === "active" ? "green" : engine.status === "configured" ? "teal" : "gray"} />
              </div>
              <p className="engine-detail">{engine.detail}</p>
            </div>
          ))}
        </div>
      </section>

      {data.warnings.length ? (
        <section className="card">
          <div className="card-heading"><div><div className="eyebrow">WARNINGS</div><h2>Attention needed</h2></div></div>
          <ul className="warning-list">{data.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>
        </section>
      ) : null}
    </div>
  );
}
