import { useApi } from "../hooks/useApi";
import type { StreamingStatus, SystemHealth as Health } from "../types";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime, titleCase } from "../format";

export function SystemHealth() {
  const { data, error, loading, reload } = useApi<Health>("/api/health");
  const streaming = useApi<StreamingStatus>("/api/streaming/status", undefined, {
    ttlMs: 2000,
    refreshMs: 5000,
  });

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

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">STREAMING</div>
            <h2>Binance USD-M websocket feed</h2>
          </div>
          <div className="button-row">
            <StatusBadge
              label={streaming.data?.connected ? "Connected" : streaming.data?.enabled ? "Disconnected" : "Disabled"}
              tone={streaming.data?.connected ? "green" : streaming.data?.enabled ? "amber" : "gray"}
              dot
            />
            <span className="muted">{streaming.data?.messages?.toLocaleString() ?? 0} messages</span>
          </div>
        </div>
        {streaming.data?.enabled ? (
          <>
            <div className="stat-grid">
              <div className="stat-card"><span className="stat-label">Latency p50</span><div className="stat-value">{streaming.data.latency_ms.p50?.toFixed(0) ?? "—"} ms</div></div>
              <div className="stat-card"><span className="stat-label">Latency p95</span><div className="stat-value">{streaming.data.latency_ms.p95?.toFixed(0) ?? "—"} ms</div></div>
              <div className="stat-card"><span className="stat-label">Latency p99</span><div className="stat-value">{streaming.data.latency_ms.p99?.toFixed(0) ?? "—"} ms</div></div>
              <div className="stat-card"><span className="stat-label">Recorded rows</span><div className="stat-value">{(streaming.data.recorder?.rows ?? 0).toLocaleString()}</div></div>
            </div>
            <ul className="provider-list">
              <li>
                <div>
                  <strong>Symbols</strong>
                  <div className="muted">{streaming.data.symbols.join(" · ")}</div>
                </div>
                <StatusBadge label={streaming.data.stale_symbols.length ? `${streaming.data.stale_symbols.length} stale` : "fresh"} tone={streaming.data.stale_symbols.length ? "amber" : "green"} />
              </li>
              <li>
                <div>
                  <strong>Recorder</strong>
                  <div className="muted">
                    {streaming.data.recorder?.files ?? 0} files · {((streaming.data.recorder?.bytes ?? 0) / 1024 / 1024).toFixed(1)} MB
                  </div>
                </div>
                <span className="muted">{formatTime(streaming.data.last_message_at ?? null)}</span>
              </li>
            </ul>
            {streaming.data.last_error ? <div className="notice error">{streaming.data.last_error}</div> : null}
          </>
        ) : <div className="empty-state">{streaming.data?.message ?? "Streaming ingest is disabled."}</div>}
      </section>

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
