import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { ResearchPreviewResponse } from "../types";
import { StatusBadge } from "../components/StatusBadge";
import { formatTime } from "../format";

const noteSections = [
  ["01-Daily", "Daily market, portfolio, risk, signal, and model reports."],
  ["02-News-Events", "One structured note per news event with facts and provenance."],
  ["03-Assets", "Optional per-asset thesis and invalidation notes."],
  ["04-Strategies", "Strategy hypotheses, test results, and retirement notes."],
  ["05-Lessons", "Post-mortems and operational lessons."],
];

export function Research() {
  const { data, error, loading, reload } = useApi<ResearchPreviewResponse>(
    "/api/research/preview",
  );
  const [copied, setCopied] = useState(false);

  async function copyMarkdown() {
    if (!data) return;
    try {
      await navigator.clipboard.writeText(data.markdown);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      setCopied(false);
    }
  }

  if (loading && !data) return <div className="page-state">Rendering today's research note…</div>;
  if (error || !data) {
    return (
      <div className="page-state error-state">
        <strong>Could not render the daily note.</strong>
        <span>{error ?? "Unknown API error"}</span>
        <button onClick={() => void reload()}>Retry</button>
      </div>
    );
  }

  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">RESEARCH MEMORY · PHASE 9</div>
          <h1>Obsidian-connected research</h1>
          <p className="muted">
            Notes are generated from the same database as the dashboard. The local REST API writes
            them into your vault; the preview below never leaves this machine.
          </p>
        </div>
        <div className="heading-actions">
          <StatusBadge
            label={data.obsidian_configured ? "Vault key configured" : "Vault key missing"}
            tone={data.obsidian_configured ? "green" : "amber"}
            dot
          />
          <button className="button secondary" onClick={() => void reload()}>
            Refresh
          </button>
        </div>
      </div>

      {!data.obsidian_configured ? (
        <div className="notice error">
          <strong>OBSIDIAN_API_KEY is not set in the project .env.</strong> The preview works, but
          writing to the vault is disabled until the key is present.
        </div>
      ) : null}

      <div className="two-column">
        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">VAULT</div>
              <h2>{data.vault}</h2>
            </div>
            <StatusBadge
              label={data.base_url.includes("27124") ? "HTTPS loopback" : "HTTP loopback"}
              tone="teal"
            />
          </div>
          <div className="limit-list">
            <div className="limit-row"><span>Endpoint</span><strong>{data.base_url}</strong></div>
            <div className="limit-row"><span>Note path</span><strong>{data.note_path}</strong></div>
            <div className="limit-row"><span>Rendered</span><strong>{formatTime(data.as_of)}</strong></div>
          </div>
          <div className="button-row">
            <button className="button" onClick={() => void copyMarkdown()}>
              {copied ? "Copied" : "Copy Markdown"}
            </button>
            <Link className="button secondary" to="/newsroom">Newsroom →</Link>
          </div>
        </section>

        <section className="card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">WRITE PATH</div>
              <h2>Two commands</h2>
            </div>
          </div>
          <div className="command-stack">
            <code>python -m nexus.cli obsidian-daily</code>
            <code>python -m nexus.cli obsidian-note --event-id &lt;id&gt;</code>
          </div>
          <div className="limit-list">
            {noteSections.map(([folder, detail]) => (
              <div className="limit-row" key={folder}>
                <span><code>{folder}</code></span>
                <strong>{detail}</strong>
              </div>
            ))}
          </div>
        </section>
      </div>

      <section className="card">
        <div className="card-heading">
          <div>
            <div className="eyebrow">TODAY'S NOTE</div>
            <h2>Generated preview</h2>
          </div>
          <span className="muted">{data.markdown.split("\n").length} lines</span>
        </div>
        <pre className="json-block markdown-preview">{data.markdown}</pre>
      </section>
    </div>
  );
}
