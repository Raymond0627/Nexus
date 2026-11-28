import type { ComponentType } from "react";

interface PageModule {
  default: ComponentType;
}

export const pageLoaders = {
  overview: () =>
    import("./pages/Overview").then((module) => ({ default: module.Overview })),
  markets: () =>
    import("./pages/Markets").then((module) => ({ default: module.Markets })),
  assetDetail: () =>
    import("./pages/AssetDetail").then((module) => ({ default: module.AssetDetail })),
  intelligence: () =>
    import("./pages/Intelligence").then((module) => ({ default: module.Intelligence })),
  predictions: () =>
    import("./pages/Predictions").then((module) => ({ default: module.Predictions })),
  newsroom: () =>
    import("./pages/Newsroom").then((module) => ({ default: module.Newsroom })),
  paper: () =>
    import("./pages/PaperTrading").then((module) => ({ default: module.PaperTrading })),
  futures: () =>
    import("./pages/FuturesPaper").then((module) => ({ default: module.FuturesPaper })),
  botLab: () =>
    import("./pages/BotLab").then((module) => ({ default: module.BotLab })),
  portfolio: () =>
    import("./pages/Portfolio").then((module) => ({ default: module.Portfolio })),
  backtesting: () =>
    import("./pages/Backtesting").then((module) => ({ default: module.Backtesting })),
  modelLab: () =>
    import("./pages/ModelLab").then((module) => ({ default: module.ModelLab })),
  research: () =>
    import("./pages/Research").then((module) => ({ default: module.Research })),
  health: () =>
    import("./pages/SystemHealth").then((module) => ({ default: module.SystemHealth })),
} satisfies Record<string, () => Promise<PageModule>>;

export type PageKey = keyof typeof pageLoaders;

const routeKeys: Record<string, PageKey> = {
  "/": "overview",
  "/markets": "markets",
  "/asset": "assetDetail",
  "/intelligence": "intelligence",
  "/predictions": "predictions",
  "/newsroom": "newsroom",
  "/paper": "paper",
  "/futures": "futures",
  "/bots": "botLab",
  "/portfolio": "portfolio",
  "/backtesting": "backtesting",
  "/model-lab": "modelLab",
  "/research": "research",
  "/health": "health",
};

/** Start downloading a route chunk without navigating to it. */
export function preloadPage(path: string): void {
  const key = routeKeys[path];
  if (key) void pageLoaders[key]();
}
