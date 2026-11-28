import { Link } from "react-router-dom";

export function Placeholder({
  title,
  phase,
  detail,
}: {
  title: string;
  phase: string;
  detail: string;
}) {
  return (
    <div className="stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">{phase.toUpperCase()}</div>
          <h1>{title}</h1>
          <p className="muted">{detail}</p>
        </div>
      </div>
      <section className="card placeholder-card">
        <div className="placeholder-mark">N</div>
        <h2>Not part of Phase 0–3</h2>
        <p>
          The route exists so the information architecture is visible, but no mock data is
          shown here. This screen will be implemented in {phase}.
        </p>
        <Link className="button secondary" to="/">Back to overview</Link>
      </section>
    </div>
  );
}
