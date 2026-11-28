export type Tone = "green" | "red" | "amber" | "teal" | "blue" | "gray";

export function StatusBadge({
  label,
  tone = "gray",
  dot = false,
}: {
  label: string;
  tone?: Tone;
  dot?: boolean;
}) {
  return (
    <span className={`badge badge-${tone}`}>
      {dot ? <span className="badge-dot" /> : null}
      {label}
    </span>
  );
}

export function toneForTrend(trend: string): Tone {
  if (trend === "bull") return "green";
  if (trend === "bear") return "red";
  if (trend === "sideways") return "amber";
  return "gray";
}

export function toneForBias(bias: string): Tone {
  if (bias === "long") return "green";
  if (bias === "short") return "red";
  return "gray";
}

export function toneForVolatility(volatility: string): Tone {
  if (volatility === "high" || volatility === "extreme") return "amber";
  if (volatility === "low") return "blue";
  return "teal";
}
