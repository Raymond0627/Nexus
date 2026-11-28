import type { ReactNode } from "react";

export function StatCard({
  label,
  value,
  hint,
  tone,
  children,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: "positive" | "negative" | "neutral";
  children?: ReactNode;
}) {
  return (
    <section className="stat-card">
      <div className="stat-label">{label}</div>
      <div className={`stat-value ${tone ?? "neutral"}`}>{value}</div>
      {hint ? <div className="stat-hint">{hint}</div> : null}
      {children}
    </section>
  );
}
