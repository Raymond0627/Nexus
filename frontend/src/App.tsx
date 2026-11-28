import { lazy } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Placeholder } from "./pages/Placeholder";
import { pageLoaders } from "./pageLoaders";

const Overview = lazy(pageLoaders.overview);
const Markets = lazy(pageLoaders.markets);
const AssetDetail = lazy(pageLoaders.assetDetail);
const Intelligence = lazy(pageLoaders.intelligence);
const Predictions = lazy(pageLoaders.predictions);
const Newsroom = lazy(pageLoaders.newsroom);
const PaperTrading = lazy(pageLoaders.paper);
const FuturesPaper = lazy(pageLoaders.futures);
const BotLab = lazy(pageLoaders.botLab);
const Portfolio = lazy(pageLoaders.portfolio);
const Backtesting = lazy(pageLoaders.backtesting);
const ModelLab = lazy(pageLoaders.modelLab);
const Research = lazy(pageLoaders.research);
const SystemHealth = lazy(pageLoaders.health);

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
          <Route path="/futures" element={<FuturesPaper />} />
          <Route path="/bots" element={<BotLab />} />
          <Route path="/portfolio" element={<Portfolio />} />
          <Route path="/backtesting" element={<Backtesting />} />
          <Route path="/research" element={<Research />} />
          <Route path="/model-lab" element={<ModelLab />} />
          <Route
            path="*"
            element={
              <Placeholder
                title="Not found"
                phase="NEXUS"
                detail="The requested workspace page does not exist."
              />
            }
          />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
