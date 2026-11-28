import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Overview } from "./pages/Overview";
import { Markets } from "./pages/Markets";
import { AssetDetail } from "./pages/AssetDetail";
import { Intelligence } from "./pages/Intelligence";
import { Newsroom } from "./pages/Newsroom";
import { Predictions } from "./pages/Predictions";
import { PaperTrading } from "./pages/PaperTrading";
import { Portfolio } from "./pages/Portfolio";
import { Backtesting } from "./pages/Backtesting";
import { ModelLab } from "./pages/ModelLab";
import { Research } from "./pages/Research";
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
          <Route path="/predictions" element={<Predictions />} />
          <Route path="/newsroom" element={<Newsroom />} />
          <Route path="/health" element={<SystemHealth />} />
          <Route path="/paper" element={<PaperTrading />} />
          <Route path="/portfolio" element={<Portfolio />} />
          <Route path="/backtesting" element={<Backtesting />} />
          <Route path="/research" element={<Research />} />
          <Route path="/model-lab" element={<ModelLab />} />
          <Route
            path="*"
            element={<Placeholder title="Not found" phase="NEXUS" detail="The requested workspace page does not exist." />}
          />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
