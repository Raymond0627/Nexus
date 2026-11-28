import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  createChart,
  type CandlestickData,
  type IChartApi,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";

export interface ChartCandle {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

interface Props {
  candles: ChartCandle[];
  livePrice: number | null;
  intervalSeconds: number;
  symbol: string;
}

function toSeconds(value: string): number {
  return Math.floor(new Date(value).getTime() / 1000);
}

export function FuturesChart({ candles, livePrice, intervalSeconds, symbol }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const loadedKey = useRef("");
  const liveCandle = useRef<CandlestickData<UTCTimestamp> | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const chart = createChart(container, {
      autoSize: true,
      height: 560,
      layout: {
        background: { type: ColorType.Solid, color: "#151a21" },
        textColor: "#848e9c",
        fontFamily: "Inter, Segoe UI, system-ui, sans-serif",
      },
      grid: {
        vertLines: { color: "#232a33" },
        horzLines: { color: "#232a33" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#2b3139" },
      timeScale: {
        borderColor: "#2b3139",
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 4,
      },
    });
    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#0ecb81",
      downColor: "#f6465d",
      borderVisible: false,
      wickUpColor: "#0ecb81",
      wickDownColor: "#f6465d",
      priceLineVisible: true,
      lastValueVisible: true,
    });
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "",
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });
    chartRef.current = chart;
    candleRef.current = candleSeries;
    volumeRef.current = volumeSeries;
    return () => {
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
    };
  }, []);

  useEffect(() => {
    const candleSeries = candleRef.current;
    const volumeSeries = volumeRef.current;
    const chart = chartRef.current;
    if (!candleSeries || !volumeSeries || !chart || candles.length === 0) return;
    const candleData: CandlestickData<UTCTimestamp>[] = candles.map((point) => ({
      time: toSeconds(point.time) as UTCTimestamp,
      open: point.open,
      high: point.high,
      low: point.low,
      close: point.close,
    }));
    const volumeData = candles.map((point) => ({
      time: toSeconds(point.time) as UTCTimestamp,
      value: point.volume,
      color: point.close >= point.open ? "rgba(14,203,129,0.35)" : "rgba(246,70,93,0.35)",
    }));
    candleSeries.setData(candleData);
    volumeSeries.setData(volumeData);
    liveCandle.current = candleData[candleData.length - 1];
    const key = `${symbol}:${intervalSeconds}`;
    if (loadedKey.current !== key) {
      loadedKey.current = key;
      chart.timeScale().fitContent();
    }
  }, [candles, symbol, intervalSeconds]);

  useEffect(() => {
    const candleSeries = candleRef.current;
    const volumeSeries = volumeRef.current;
    if (!candleSeries || !volumeSeries || livePrice === null || livePrice <= 0) return;
    const key = `${symbol}:${intervalSeconds}`;
    if (loadedKey.current !== key) return;
    const bucket = Math.floor(Date.now() / 1000 / intervalSeconds) * intervalSeconds;
    const previous = liveCandle.current;
    if (previous && bucket < Number(previous.time)) return;
    const next: CandlestickData<UTCTimestamp> = {
      time: bucket as UTCTimestamp,
      open: previous && previous.time === bucket ? previous.open : livePrice,
      high: previous && previous.time === bucket
        ? Math.max(previous.high, livePrice)
        : livePrice,
      low: previous && previous.time === bucket
        ? Math.min(previous.low, livePrice)
        : livePrice,
      close: livePrice,
    };
    candleSeries.update(next);
    if (!previous || previous.time !== bucket) {
      volumeSeries.update({
        time: bucket as UTCTimestamp,
        value: 0,
        color: next.close >= next.open ? "rgba(14,203,129,0.35)" : "rgba(246,70,93,0.35)",
      });
    }
    liveCandle.current = next;
  }, [livePrice, intervalSeconds, symbol]);

  return <div className="futures-chart-canvas" ref={containerRef} />;
}
