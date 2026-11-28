import type { EngineStatus } from "../types";
import { StatusBadge, type Tone } from "./StatusBadge";

function toneForStatus(status: string): Tone {
  if (status === "active") return "green";
  if (status === "ready") return "teal";
  if (status === "configured") return "teal";
  if (status === "idle") return "blue";
  if (status === "deferred") return "gray";
  if (status === "planned") return "gray";
  if (status === "not_configured") return "amber";
  return "gray";
}

export function EngineCard({ engine }: { engine: EngineStatus }) {
  return (
    <article className="engine-card">
      <div className="engine-card-top">
        <div>
          <div className="engine-name">{engine.name}</div>
          <div className="engine-phase">{engine.phase}</div>
        </div>
        <StatusBadge label={engine.status.replace("_", " ")} tone={toneForStatus(engine.status)} dot />
      </div>
      <p className="engine-detail">{engine.detail}</p>
    </article>
  );
}
