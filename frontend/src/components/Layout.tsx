import { Suspense } from "react";
import { NavLink, Outlet } from "react-router-dom";
import { useApi } from "../hooks/useApi";
import type { SystemHealth } from "../types";
import { titleCase } from "../format";
import { preloadPage } from "../pageLoaders";

const primary = [
  { to: "/", label: "Overview", end: true },
  { to: "/markets", label: "Markets" },
  { to: "/intelligence", label: "Intelligence" },
  { to: "/predictions", label: "AI Predictions" },
  { to: "/newsroom", label: "Newsroom" },
];

const trading = [
  { to: "/futures", label: "Futures Paper" },
  { to: "/bots", label: "Bot Lab" },
  { to: "/paper", label: "Spot Paper" },
  { to: "/portfolio", label: "Portfolio & Risk" },
  { to: "/backtesting", label: "Backtesting" },
];

const research = [
  { to: "/research", label: "Research Memory" },
  { to: "/model-lab", label: "Model Lab" },
  { to: "/health", label: "System Health" },
];

function NavSection({
  title,
  items,
}: {
  title: string;
  items: { to: string; label: string; phase?: string; end?: boolean }[];
}) {
  return (
    <div className="nav-section">
      <div className="nav-heading">{title}</div>
      {items.map((item) =>
        item.phase ? (
          <span className="nav-item disabled" key={item.to}>
            <span>{item.label}</span>
            <span className="nav-phase">{item.phase}</span>
          </span>
        ) : (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) => `nav-item${isActive ? " active" : ""}`}
            onMouseEnter={() => preloadPage(item.to)}
            onFocus={() => preloadPage(item.to)}
            onPointerDown={() => preloadPage(item.to)}
          >
            <span>{item.label}</span>
          </NavLink>
        ),
      )}
    </div>
  );
}

export function Layout() {
  const health = useApi<SystemHealth>("/api/health");
  const status = health.data?.status ?? "loading";

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">N</div>
          <div>
            <div className="brand-name">NEXUS</div>
            <div className="brand-sub">Crypto Intelligence</div>
          </div>
        </div>

        <nav className="nav">
          <NavSection title="Workspace" items={primary} />
          <NavSection title="Trading" items={trading} />
          <NavSection title="Research" items={research} />
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-note">
            <span className="paper-dot" />
            Paper mode only
          </div>
          <div className="sidebar-version">Phase 9–14 · v0.1.0</div>
        </div>
      </aside>

      <div className="main-column">
        <header className="topbar">
          <div className="topbar-title">
            <span className="topbar-kicker">LOCAL-FIRST WORKSPACE</span>
            <span className="topbar-separator">/</span>
            <span className="muted">NEXUS Crypto AI</span>
          </div>
          <div className="topbar-actions">
            <span className={`health-dot ${status}`} />
            <span className="muted topbar-status">
              Data: {titleCase(status)}
              {health.data?.last_update ? ` · ${titleCase("updated")} ${health.data.last_update.slice(11, 16)} UTC` : ""}
            </span>
            <span className="paper-badge">PAPER MODE</span>
          </div>
        </header>
        <main className="page">
          <Suspense fallback={<div className="page-state">Loading page…</div>}>
            <Outlet />
          </Suspense>
        </main>
        <footer className="page-footer">
          NEXUS Crypto AI · Research and simulation only · Not financial advice
        </footer>
      </div>
    </div>
  );
}
