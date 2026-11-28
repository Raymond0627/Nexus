import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Overview } from "./pages/Overview";
import { Markets } from "./pages/Markets";
import { AssetDetail } from "./pages/AssetDetail";
import { Intelligence } from "./pages/Intelligence";
import { Newsroom } from "./pages/Newsroom";
import { SystemHealth } from "./pages/SystemHealth";
import { Placeholder } from "./pages/Placeholder";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Overview />} />
          <Route path="/markets" element={<Markets />} />
          <Route path="/asset" element={<AssetDetail />} />
          <Route path="/intelligence" element={<Intelligence />} />
          <Route path="/newsroom" element={<Newsroom />} />
          <Route path="/health" element={<SystemHealth />} />
          <Route
            path="/predictions"
            element={<Placeholder title="AI Predictions" phase="Phase 10" detail="Calibrated probability distributions for 1h, 4h, and 1d horizons." />}
          />
          <Route
            path="/paper"
            element={<Placeholder title="Paper Trading" phase="Phase 12" detail="Manual approval queue, simulated orders, fills, and the portfolio ledger." />}
          />
          <Route
            path="/portfolio"
            element={<Placeholder title="Portfolio & Risk" phase="Phase 12" detail="Equity curve, drawdown, exposure, correlation, and risk-limit status." />}
          />
          <Route
            path="/backtesting"
            element={<Placeholder title="Backtesting" phase="Phase 10" detail="Walk-forward evaluation, costs, funding, and strategy comparison." />}
          />
          <Route
            path="/research"
            element={<Placeholder title="Research Memory" phase="Phase 9" detail="Obsidian notes, event history, strategy knowledge, and lessons." />}
          />
          <Route
            path="/model-lab"
            element={<Placeholder title="Model Lab" phase="Phase 10" detail="Training runs, feature importance, drift, calibration, and model registry." />}
          />
          <Route
            path="*"
            element={<Placeholder title="Not found" phase="NEXUS" detail="The requested workspace page does not exist." />}
          />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
