import { useMemo, useState } from "react";
import { useApi } from "../hooks/useApi";
import type { NewsDetail, NewsListResponse, NewsRow } from "../types";
import { StatusBadge, toneForBias } from "../components/StatusBadge";
import { formatTime, titleCase } from "../format";

const CATEGORIES = [
  "all",
  "exploit",
  "regulation",
  "etf",
  "listing",
  "partnership",
  "upgrade",
  "token_unlock",
  "funding",
  "macro",
  "general",
];

const DIRECTIONS = ["all", "bullish", "bearish", "neutral", "unknown"];

function categoryTone(category: string) {
  if (category === "exploit") return "red" as const;
  if (category === "regulation") return "amber" as const;
  if (category === "etf" || category === "listing") return "teal" as const;
  if (category === "partnership" || category === "upgrade" || category === "funding") return "green" as const;
  return "gray" as const;
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function listValue(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.map((item) => String(item)).filter(Boolean);
}

function NewsDetailPanel({ eventId }: { eventId: string }) {
  const { data, error, loading } = useApi<NewsDetail>(`/api/news/${encodeURIComponent(eventId)}`);
  if (loading) return <div className="page-state">Loading event…</div>;
  if (error || !data) {
    return <div className="page-state error-state">{error ?? "Could not load event."}</div>;
  }
  const analysis = data.analysis ?? {};
  const facts = listValue(analysis.key_facts);
  const uncertainties = listValue(analysis.uncertainties);
  return (
    <article className="news-detail">
      <div className="news-detail-head">
        <div>
          <div className="eyebrow">EVENT DETAIL</div>
          <h2>{data.title}</h2>
        </div>
        <a className="text-link" href={data.url} target="_blank" rel="noreferrer">
          Original source ↗
        </a>
      </div>
      <div className="badge-row">
        <StatusBadge label={titleCase(data.direction)} tone={toneForBias(data.direction)} />
        <StatusBadge label={titleCase(data.category.replace("_", " "))} tone={categoryTone(data.category)} />
        <StatusBadge label={`${(data.credibility * 100).toFixed(0)}% credibility`} tone="gray" />
        {data.is_high_impact ? <StatusBadge label="High impact" tone="amber" dot /> : null}
      </div>
      <div className="news-meta">
        {data.source} · {formatTime(data.published_at)} · {data.cluster_members} clustered item(s)
      </div>
      <p className="news-summary">{data.summary || "No summary supplied by the source."}</p>

      <div className="news-section">
        <span className="mini-label">Verified facts</span>
        {facts.length ? (
          <ul>{facts.map((fact) => <li key={fact}>{fact}</li>)}</ul>
        ) : (
          <p className="muted">No structured facts yet. This is a rules-only record.</p>
        )}
      </div>

      <div className="news-section">
        <span className="mini-label">Interpretation (not a fact)</span>
        <p>{stringValue(analysis.interpretation) || "No AI interpretation. Add a key to enable it."}</p>
      </div>

      <div className="news-section">
        <span className="mini-label">Uncertainties</span>
        {uncertainties.length ? (
          <ul>{uncertainties.map((item) => <li key={item}>{item}</li>)}</ul>
        ) : (
          <p className="muted">No uncertainty notes recorded.</p>
        )}
      </div>

      <div className="news-model">
        <span className="mini-label">Provenance</span>
        <span>
          {data.analysis_status === "ai"
            ? `${data.model ?? "AI model"} · prompt ${data.prompt_version ?? "—"}`
            : "Rule-based classification · optional AI analysis not used"}
        </span>
      </div>
    </article>
  );
}

function NewsCard({
  row,
  selected,
  onSelect,
}: {
  row: NewsRow;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button className={`news-card${selected ? " selected" : ""}`} onClick={onSelect}>
      <div className="news-card-top">
        <div className="news-source">
          {row.source} · {formatTime(row.published_at)}
        </div>
        <StatusBadge label={titleCase(row.category.replace("_", " "))} tone={categoryTone(row.category)} />
      </div>
      <div className="news-title">{row.title}</div>
      <div className="news-card-bottom">
        <span className="asset-chips">
          {row.assets.map((asset) => <span className="asset-chip" key={asset}>{asset}</span>)}
        </span>
        <span className="news-badges">
          {row.is_high_impact ? <StatusBadge label="High impact" tone="amber" /> : null}
          <StatusBadge label={titleCase(row.direction)} tone={toneForBias(row.direction)} />
          <span className="muted">{row.cluster_id ? `${row.cluster_id.slice(0, 6)}…` : "—"}</span>
        </span>
      </div>
    </button>
  );
}

export function Newsroom() {
  const [asset, setAsset] = useState("");
  const [category, setCategory] = useState("all");
  const [direction, setDirection] = useState("all");
  const [highImpact, setHighImpact] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  const params = useMemo(
    () => ({
      limit: 100,
      asset: asset.trim() || undefined,
      category: category === "all" ? undefined : category,
      direction: direction === "all" ? undefined : direction,
      high_impact: highImpact ? true : undefined,
    }),
    [asset, category, direction, highImpact],
  );
  const { data, error, loading, reload } = useApi<NewsListResponse>("/api/news", params);

  const rows = data?.rows ?? [];
  const highImpactCount = rows.filter((row) => row.is_high_impact).length;

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">NEWS INTELLIGENCE · PHASE 4</div>
          <h1>Newsroom</h1>
          <p className="muted">
            Free RSS feeds, deduplicated and mapped to the active universe. Facts are kept
            separate from interpretation; no paid news API is used.
          </p>
        </div>
        <div className="heading-actions">
          <span className="as-of">{data ? `${data.count} events · ${formatTime(data.as_of)}` : "Loading"}</span>
          <button className="button secondary" onClick={() => void reload()}>Refresh</button>
        </div>
      </div>

      <div className="news-stats">
        <div className="mini-stat"><span className="mini-label">Events</span><strong>{rows.length}</strong></div>
        <div className="mini-stat"><span className="mini-label">High impact</span><strong>{highImpactCount}</strong></div>
        <div className="mini-stat"><span className="mini-label">Source</span><strong>Free RSS</strong></div>
        <div className="mini-stat"><span className="mini-label">AI</span><strong>{rows.some((row) => row.analysis_status === "ai") ? "Active" : "Rules"}</strong></div>
      </div>

      <section className="card">
        <div className="toolbar">
          <input
            className="search-input"
            placeholder="Filter asset (BTC, ETH…)"
            value={asset}
            onChange={(event) => setAsset(event.target.value)}
            aria-label="Filter by asset"
          />
          <select className="select-input" value={category} onChange={(event) => setCategory(event.target.value)}>
            {CATEGORIES.map((item) => <option key={item} value={item}>{titleCase(item.replace("_", " "))}</option>)}
          </select>
          <select className="select-input" value={direction} onChange={(event) => setDirection(event.target.value)}>
            {DIRECTIONS.map((item) => <option key={item} value={item}>{titleCase(item)}</option>)}
          </select>
          <button
            className={`button ${highImpact ? "active-filter" : "secondary"}`}
            onClick={() => setHighImpact((value) => !value)}
          >
            High impact
          </button>
        </div>

        {error ? (
          <div className="page-state error-state">
            <strong>Could not load news.</strong>
            <span>{error}</span>
            <button onClick={() => void reload()}>Retry</button>
          </div>
        ) : null}

        {loading && !data ? <div className="page-state">Loading news…</div> : null}

        <div className="news-layout">
          <div className="news-list">
            {rows.map((row) => (
              <NewsCard
                key={row.event_id}
                row={row}
                selected={selected === row.event_id}
                onSelect={() => setSelected(row.event_id)}
              />
            ))}
            {!loading && rows.length === 0 ? (
              <div className="empty-state">
                No news events match. Run <code>python -m nexus.cli news --no-ai</code> or
                clear the filters.
              </div>
            ) : null}
          </div>
          <div className="news-detail-column">
            {selected ? (
              <NewsDetailPanel eventId={selected} />
            ) : (
              <div className="empty-state news-empty-detail">
                Select an event to see facts, interpretation, uncertainties, and provenance.
              </div>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}
