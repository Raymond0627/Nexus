import { useEffect, useRef } from "react";
import {
  CandlestickSeries,
  ColorType,
  CrosshairMode,
  HistogramSeries,
  LineStyle,
  createChart,
  createSeriesMarkers,
  type CandlestickData,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type SeriesMarker,
  type Time,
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

export interface ChartMarker {
  id: string;
  time: string;
  position: "aboveBar" | "belowBar";
  color: string;
  shape: "arrowUp" | "arrowDown" | "circle";
  text: string;
}

export interface ChartBracket {
  id: string;
  price: number;
  color: string;
  title: string;
}

interface Props {
  candles: ChartCandle[];
  livePrice: number | null;
  intervalSeconds: number;
  symbol: string;
  markers?: ChartMarker[];
  brackets?: ChartBracket[];
  onMarkerClick?: (id: string) => void;
}

function toSeconds(value: string): number {
  return Math.floor(new Date(value).getTime() / 1000);
}

export function FuturesChart({
  candles,
  livePrice,
  intervalSeconds,
  symbol,
  markers = [],
  brackets = [],
  onMarkerClick,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const markersApiRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const markersRef = useRef<ChartMarker[]>(markers);
  const onMarkerClickRef = useRef(onMarkerClick);
  const intervalRef = useRef(intervalSeconds);
  const loadedKey = useRef("");
  const liveCandle = useRef<CandlestickData<UTCTimestamp> | null>(null);

  useEffect(() => {
    markersRef.current = markers;
  }, [markers]);
  useEffect(() => {
    onMarkerClickRef.current = onMarkerClick;
  }, [onMarkerClick]);
  useEffect(() => {
    intervalRef.current = intervalSeconds;
  }, [intervalSeconds]);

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
    const markersApi = createSeriesMarkers(candleSeries, []);
    markersApiRef.current = markersApi;
    chart.subscribeClick((param) => {
      if (!param.time) return;
      const seconds = Number(param.time);
      const tolerance = Math.max(1, intervalRef.current);
      const match = markersRef.current.find(
        (marker) => Math.abs(toSeconds(marker.time) - seconds) <= tolerance,
      );
      if (match && onMarkerClickRef.current) {
        onMarkerClickRef.current(match.id);
      }
    });
    chartRef.current = chart;
    candleRef.current = candleSeries;
    volumeRef.current = volumeSeries;
    return () => {
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      volumeRef.current = null;
      markersApiRef.current = null;
      priceLinesRef.current = [];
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
    const markersApi = markersApiRef.current;
    if (!markersApi || candles.length === 0) return;
    const first = toSeconds(candles[0].time);
    const last = toSeconds(candles[candles.length - 1].time);
    const seriesMarkers: SeriesMarker<Time>[] = markers
      .map((marker) => ({
        time: toSeconds(marker.time) as Time,
        position: marker.position,
        color: marker.color,
        shape: marker.shape,
        text: marker.text,
      }))
      .filter((marker) => Number(marker.time) >= first && Number(marker.time) <= last);
    markersApi.setMarkers(seriesMarkers);
  }, [markers, candles]);

  useEffect(() => {
    const candleSeries = candleRef.current;
    if (!candleSeries) return;
    for (const line of priceLinesRef.current) {
      candleSeries.removePriceLine(line);
    }
    priceLinesRef.current = brackets.map((bracket) =>
      candleSeries.createPriceLine({
        price: bracket.price,
        color: bracket.color,
        lineWidth: 2,
        lineStyle: bracket.title.startsWith("SL") ? LineStyle.Dashed : LineStyle.Dotted,
        axisLabelVisible: true,
        title: bracket.title,
      }),
    );
  }, [brackets]);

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
