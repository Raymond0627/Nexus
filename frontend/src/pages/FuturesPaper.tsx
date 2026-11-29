import { useMemo, useState } from "react";
import { getJson, sendJson } from "../api";
import { useApi } from "../hooks/useApi";
import type {
  BotConfigResponse,
  BotSignalsResponse,
  BotSummary,
  BotTrade,
  BotTradesResponse,
  BotToggleResponse,
  BotsResponse,
  CandlesResponse,
  FuturesAccount,
  FuturesActionResponse,
  FuturesMarketResponse,
  FuturesOrderBookResponse,
  FuturesRiskResponse,
  FuturesSignalRow,
  FuturesSignalsResponse,
  FuturesTick,
  FuturesTicksResponse,
  StreamingStatus,
} from "../types";
import { FuturesChart, type ChartBracket, type ChartMarker, type ChartCandle } from "../components/FuturesChart";
import { StatusBadge, toneForBias } from "../components/StatusBadge";
import {
  formatCompact,
  formatPercent,
  formatPrice,
  formatScore,
  formatTime,
  titleCase,
} from "../format";

const TIMEFRAMES = [
  { label: "1s", api: "1m", seconds: 1 },
  { label: "1m", api: "1m", seconds: 60 },
  { label: "5m", api: "5m", seconds: 300 },
  { label: "15m", api: "15m", seconds: 900 },
  { label: "30m", api: "30m", seconds: 1800 },
  { label: "1h", api: "1h", seconds: 3600 },
  { label: "4h", api: "4h", seconds: 14400 },
  { label: "1D", api: "1d", seconds: 86400 },
];
const TAB_KEYS = ["positions", "orders", "history", "signals", "trades", "bots"] as const;
type TabKey = (typeof TAB_KEYS)[number];

function money(value: number): string {
  return `$${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function tradeKey(trade: BotTrade): string {
  return trade.bracket_id || `${trade.account_key}-${trade.symbol}-${trade.exit_time ?? trade.entry_time}`;
}

function liquidationPrice(
  side: string,
  entry: number,
  leverage: number,
  maintenancePct: number,
): number {
  if (side === "long") return entry * (1 - 1 / leverage + maintenancePct / 100);
  return entry * (1 + 1 / leverage - maintenancePct / 100);
}

function ticksToCandles(ticks: FuturesTick[]): ChartCandle[] {
  const candles: ChartCandle[] = [];
  for (const tick of ticks) {
    const seconds = Math.floor(new Date(tick.time).getTime() / 1000);
    if (!Number.isFinite(seconds) || tick.price <= 0) continue;
    const time = new Date(seconds * 1000).toISOString();
    const previous = candles[candles.length - 1];
    if (previous && Math.floor(new Date(previous.time).getTime() / 1000) === seconds) {
      previous.high = Math.max(previous.high, tick.price);
      previous.low = Math.min(previous.low, tick.price);
      previous.close = tick.price;
      continue;
    }
    const open = previous?.close ?? tick.price;
    candles.push({
      time,
      open,
      high: Math.max(open, tick.price),
      low: Math.min(open, tick.price),
      close: tick.price,
      volume: 0,
    });
  }
  return candles;
}

function OrderBook({ data }: { data: FuturesOrderBookResponse | null }) {
  if (!data || (data.bids.length === 0 && data.asks.length === 0)) {
    return (
      <div className="empty-state">
        {data?.error ? `Depth unavailable: ${data.error}` : "Waiting for depth…"}
      </div>
    );
  }
  const quantities = [...data.bids, ...data.asks].map((row) => row[1]);
  const maxQty = Math.max(...quantities, 0.000001);
  const bidVolume = data.bids.reduce((sum, row) => sum + row[1], 0);
  const askVolume = data.asks.reduce((sum, row) => sum + row[1], 0);
  const buyRatio = bidVolume + askVolume > 0 ? (bidVolume / (bidVolume + askVolume)) * 100 : 50;
  const asks = data.asks.slice(0, 10).reverse();
  const bids = data.bids.slice(0, 10);
  return (
    <div className="orderbook">
      <div className="ob-head"><span>Price (USDT)</span><span>Size</span></div>
      <div className="ob-side asks">
        {asks.map(([price, qty]) => (
          <div className="ob-row ask" key={`a-${price}`}>
            <span className="ob-bar" style={{ width: `${(qty / maxQty) * 100}%` }} />
            <span className="ob-price">{formatPrice(price)}</span>
            <span className="ob-qty">{qty.toFixed(4)}</span>
          </div>
        ))}
      </div>
      <div className="ob-spread">
        <strong>{formatPrice(data.asks[0]?.[0] ?? 0)}</strong>
        <span>spread {formatPrice(data.spread)}</span>
      </div>
      <div className="ob-side bids">
        {bids.map(([price, qty]) => (
          <div className="ob-row bid" key={`b-${price}`}>
            <span className="ob-bar" style={{ width: `${(qty / maxQty) * 100}%` }} />
            <span className="ob-price">{formatPrice(price)}</span>
            <span className="ob-qty">{qty.toFixed(4)}</span>
          </div>
        ))}
      </div>
      <div className="ob-ratio">
        <div className="ob-ratio-bar">
          <span className="bid" style={{ width: `${buyRatio}%` }} />
          <span className="ask" style={{ width: `${100 - buyRatio}%` }} />
        </div>
        <div className="ob-ratio-labels">
          <span className="positive">B {buyRatio.toFixed(1)}%</span>
          <span className="negative">{(100 - buyRatio).toFixed(1)}% S</span>
        </div>
      </div>
    </div>
  );
}

export function FuturesPaper() {
  const account = useApi<FuturesAccount>("/api/futures/account", undefined, {
    ttlMs: 500,
    refreshMs: 1000,
  });
  const market = useApi<FuturesMarketResponse>("/api/futures/market", undefined, {
    ttlMs: 500,
    refreshMs: 1000,
  });
  const signals = useApi<FuturesSignalsResponse>("/api/futures/signals", undefined, {
    ttlMs: 3000,
    refreshMs: 6000,
  });
  const bots = useApi<BotsResponse>("/api/bots", undefined, {
    ttlMs: 2000,
    refreshMs: 5000,
  });
  const streaming = useApi<StreamingStatus>("/api/streaming/status", undefined, {
    ttlMs: 2000,
    refreshMs: 5000,
  });
  const risk = useApi<FuturesRiskResponse>("/api/futures/risk", undefined, {
    ttlMs: 2000,
    refreshMs: 4000,
  });
  const [symbol, setSymbol] = useState(
    () => new URLSearchParams(window.location.search).get("symbol") ?? "BTC/USDT",
  );
  const [intervalLabel, setIntervalLabel] = useState("1m");
  const [side, setSide] = useState<"long" | "short">("long");
  const [margin, setMargin] = useState("250");
  const [leverage, setLeverage] = useState("3");
  const [stop, setStop] = useState("");
  const [takeProfit, setTakeProfit] = useState("");
  const [autoPaper, setAutoPaper] = useState(false);
  const [activeTab, setActiveTab] = useState<TabKey>(() => {
    const requested = new URLSearchParams(window.location.search).get("tab");
    return requested && (TAB_KEYS as readonly string[]).includes(requested)
      ? (requested as TabKey)
      : "positions";
  });
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [selectedTradeId, setSelectedTradeId] = useState<string | null>(null);
  const [tradeResultFilter, setTradeResultFilter] = useState<"all" | "win" | "loss">("all");
  const [tradeBotFilter, setTradeBotFilter] = useState("all");
  const botTrades = useApi<BotTradesResponse>(
    "/api/bots/trades",
    { symbol, limit: 500 },
    { ttlMs: 3000, refreshMs: 10_000 },
  );

  const interval = TIMEFRAMES.find((item) => item.label === intervalLabel) ?? TIMEFRAMES[1];
  const isOneSecond = intervalLabel === "1s";
  const candles = useApi<CandlesResponse>(
    "/api/assets/candles",
    { symbol, timeframe: interval.api, limit: 240 },
    { ttlMs: 5000, refreshMs: 10000, enabled: !isOneSecond },
  );
  const ticks = useApi<FuturesTicksResponse>(
    "/api/futures/ticks",
    { symbol, limit: 300 },
    { ttlMs: 500, refreshMs: 1000, enabled: isOneSecond },
  );
  const orderBook = useApi<FuturesOrderBookResponse>(
    "/api/futures/orderbook",
    { symbol, limit: 10 },
    { ttlMs: 500, refreshMs: 1000 },
  );

  const quote = market.data?.quotes.find((item) => item.symbol === symbol);
  const mark = quote?.mark_price ?? 0;
  const change = quote?.change_24h_pct ?? 0;
  const leverageNumber = Number(leverage) || 1;
  const marginNumber = Number(margin) || 0;
  const maintenance = Number(risk.data?.limits.maintenance_margin_pct ?? 0.5);
  const estimatedLiquidation = mark > 0
    ? liquidationPrice(side, mark, leverageNumber, maintenance)
    : 0;
  const estimatedNotional = marginNumber * leverageNumber;
  const estimatedQuantity = mark > 0 ? estimatedNotional / mark : 0;
  const requiresStop = leverageNumber >= 10 && !stop;
  const pending = account.data?.orders.filter((order) => order.status === "pending") ?? [];
  const recent = account.data?.orders.filter((order) => order.status !== "pending").slice(0, 20) ?? [];
  const checks = risk.data?.checks ?? [];
  const blocked = checks.filter((check) => check.status === "blocked");
  const tradeableSignals = signals.data?.rows.filter((row) => row.tradeable) ?? [];
  const chartCandles = useMemo(
    () => (isOneSecond ? ticksToCandles(ticks.data?.ticks ?? []) : (candles.data?.points ?? [])),
    [isOneSecond, ticks.data, candles.data],
  );
  const chartCount = isOneSecond ? ticks.data?.count ?? 0 : candles.data?.count ?? 0;
  const selectedCheck = checks.find((check) => check.key === "kill_switch");
  const trades = botTrades.data?.trades ?? [];
  const filteredTrades = useMemo(
    () =>
      trades.filter((trade) => {
        if (tradeBotFilter !== "all" && trade.account_key !== tradeBotFilter) return false;
        if (tradeResultFilter === "win" && trade.pnl <= 0) return false;
        if (tradeResultFilter === "loss" && trade.pnl >= 0) return false;
        return true;
      }),
    [trades, tradeBotFilter, tradeResultFilter],
  );
  const selectedTrade = trades.find((trade) => tradeKey(trade) === selectedTradeId) ?? null;
  const chartMarkers = useMemo<ChartMarker[]>(() => {
    const markers: ChartMarker[] = [];
    for (const trade of trades) {
      if (!trade.entry_time || !trade.exit_time) continue;
      const isLong = trade.side === "long";
      markers.push({
        id: tradeKey(trade),
        time: trade.entry_time,
        position: isLong ? "belowBar" : "aboveBar",
        color: isLong ? "#0ecb81" : "#f6465d",
        shape: isLong ? "arrowUp" : "arrowDown",
        text: isLong ? "L" : "S",
      });
      const win = trade.pnl >= 0;
      const exitLabel = win ? "TP" : trade.exit_reason === "stop" ? "SL" : "X";
      markers.push({
        id: tradeKey(trade),
        time: trade.exit_time,
        position: isLong ? "aboveBar" : "belowBar",
        color: win ? "#0ecb81" : "#f6465d",
        shape: "circle",
        text: exitLabel,
      });
    }
    return markers;
  }, [trades]);
  const chartBrackets = useMemo<ChartBracket[]>(() => {
    const lines: ChartBracket[] = [];
    for (const bot of bots.data?.bots ?? []) {
      for (const position of bot.open_positions) {
        if (position.symbol !== symbol) continue;
        lines.push(
          { id: `${position.bracket_id}-entry`, price: position.entry_price, color: "#f0b90b", title: `E ${bot.key}` },
          { id: `${position.bracket_id}-stop`, price: position.stop_price, color: "#f6465d", title: `SL ${bot.key}` },
          { id: `${position.bracket_id}-tp`, price: position.take_profit_price, color: "#0ecb81", title: `TP ${bot.key}` },
        );
      }
    }
    return lines;
  }, [bots.data, symbol]);

  async function refreshAll() {
    await Promise.all([
      account.reload(),
      market.reload(),
      signals.reload(),
      bots.reload(),
      botTrades.reload(),
      streaming.reload(),
      risk.reload(),
      orderBook.reload(),
      isOneSecond ? ticks.reload() : candles.reload(),
    ]);
  }

  async function act(key: string, action: () => Promise<FuturesActionResponse>) {
    setBusy(key);
    setNotice(null);
    setActionError(null);
    try {
      const result = await action();
      setNotice(result.message);
      await refreshAll();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Futures action failed");
    } finally {
      setBusy(null);
    }
  }

  async function submit(quick: boolean) {
    const body = {
      symbol,
      side,
      margin: marginNumber,
      leverage: leverageNumber,
      stop_price: stop ? Number(stop) : null,
      take_profit_price: takeProfit ? Number(takeProfit) : null,
    };
    await act(quick ? "quick" : "queue", () =>
      sendJson<FuturesActionResponse>(
        quick ? "/api/futures/orders/quick" : "/api/futures/orders",
        "POST",
        body,
      ),
    );
  }

  function loadSignal(row: FuturesSignalRow) {
    setSymbol(row.symbol);
    setSide(row.side === "short" ? "short" : "long");
    setMargin(String(Math.max(10, Math.round(row.margin))));
    setLeverage(String(row.leverage));
    setStop(row.stop_price.toFixed(6));
    setTakeProfit(row.take_profit_price.toFixed(6));
    setNotice(`Loaded ${row.side} ${row.symbol} into the ticket`);
  }

  async function queueSignal(row: FuturesSignalRow) {
    await act(`signal-${row.symbol}`, () =>
      sendJson<FuturesActionResponse>("/api/futures/orders", "POST", {
        symbol: row.symbol,
        side: row.side,
        margin: row.margin,
        leverage: row.leverage,
        stop_price: row.stop_price,
        take_profit_price: row.take_profit_price,
      }),
    );
  }

  function exportTradesCsv() {
    const columns = [
      "exit_time",
      "bot",
      "symbol",
      "side",
      "entry_price",
      "exit_price",
      "margin",
      "leverage",
      "pnl",
      "return_pct",
      "fees",
      "funding",
      "exit_reason",
      "ev_net_edge_pct",
      "ev_cost_pct",
      "ev_tp_cost_multiple",
      "bracket_id",
    ];
    const escape = (value: unknown) => `"${String(value ?? "").replace(/"/g, '""')}"`;
    const lines = [
      columns.join(","),
      ...filteredTrades.map((trade) =>
        [
          trade.exit_time,
          trade.account_name,
          trade.symbol,
          trade.side,
          trade.entry_price,
          trade.exit_price,
          trade.margin,
          trade.leverage,
          trade.pnl,
          trade.return_pct,
          trade.fees,
          trade.funding,
          trade.exit_reason,
          trade.ev_net_edge_pct,
          trade.ev_cost_pct,
          trade.ev_tp_cost_multiple,
          trade.bracket_id,
        ]
          .map(escape)
          .join(","),
      ),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `nexus-bot-trades-${symbol.replace("/", "-")}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function toggleBot(bot: BotSummary) {
    const action = bot.enabled ? "stop" : "start";
    setBusy(`bot-${bot.key}`);
    setNotice(null);
    setActionError(null);
    try {
      const result = await sendJson<BotToggleResponse>(`/api/bots/${bot.key}/${action}`, "POST");
      setNotice(result.message);
      await bots.reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Bot action failed");
    } finally {
      setBusy(null);
    }
  }

  async function changeBotTimeframe(bot: BotSummary, timeframe: string) {
    setBusy(`bot-timeframe-${bot.key}`);
    setNotice(null);
    setActionError(null);
    try {
      const result = await sendJson<BotConfigResponse>(
        `/api/bots/${bot.key}/config`,
        "PATCH",
        { timeframe },
      );
      setNotice(result.message);
      await bots.reload();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not update timeframe");
    } finally {
      setBusy(null);
    }
  }

  async function useBotSignal(bot: BotSummary) {
    setBusy(`bot-signal-${bot.key}`);
    setNotice(null);
    setActionError(null);
    try {
      const result = await getJson<BotSignalsResponse>(
        `/api/bots/${bot.key}/signals?limit=1`,
        { force: true, ttlMs: 0 },
      );
      const signal = result.signals[0];
      if (!signal) {
        setNotice(`${bot.name} has no qualifying signal right now.`);
        return;
      }
      setSymbol(signal.symbol);
      setSide(signal.side === "short" ? "short" : "long");
      setMargin(String(Math.max(10, Math.round(signal.margin))));
      setLeverage(String(signal.leverage));
      setStop(signal.stop_price.toFixed(6));
      setTakeProfit(signal.take_profit_price.toFixed(6));
      setNotice(`Loaded ${bot.name} ${signal.side} ${signal.symbol} into the ticket`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not load the bot signal");
    } finally {
      setBusy(null);
    }
  }

  if (account.loading && !account.data) {
    return <div className="page-state">Loading the paper futures account…</div>;
  }
  if (account.error || !account.data) {
    return (
      <div className="page-state error-state">
        <strong>Could not load the paper futures account.</strong>
        <span>{account.error ?? "Unknown API error"}</span>
        <button onClick={() => void refreshAll()}>Retry</button>
      </div>
    );
  }

  const state = account.data;

  return (
    <div className="futures-page stack">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PAPER FUTURES · PERPETUAL</div>
          <h1>Scalping terminal</h1>
          <p className="muted">
            1s/1m/5m/15m/1h/4h/1D candles, one-second marks, order-book depth, long/short,
            leverage, funding, liquidation, and auto-paper. Paper only.
          </p>
        </div>
        <div className="heading-actions">
          <StatusBadge
            label={selectedCheck?.status === "blocked" ? "Kill switch" : "Paper only"}
            tone={selectedCheck?.status === "blocked" ? "red" : "green"}
            dot
          />
          <StatusBadge
            label={
              streaming.data?.stale_symbols.length
                ? "Stream stale"
                : streaming.data?.connected
                  ? "Stream live"
                  : "REST fallback"
            }
            tone={
              streaming.data?.stale_symbols.length
                ? "amber"
                : streaming.data?.connected
                  ? "green"
                  : "gray"
            }
            dot
          />
          <button className="button secondary" onClick={() => void refreshAll()}>Refresh</button>
        </div>
      </div>

      {notice ? <div className="notice success">{notice}</div> : null}
      {actionError ? <div className="notice error">{actionError}</div> : null}
      {blocked.length ? (
        <div className="notice error">
          <strong>{blocked.length} futures gate(s) blocked.</strong>{" "}
          {blocked.map((check) => check.detail).join(" · ")}
        </div>
      ) : null}

      <div className="futures-account-bar">
        <div><span>Equity</span><strong>{money(state.equity)}</strong></div>
        <div><span>Available</span><strong>{money(state.available_margin)}</strong></div>
        <div><span>Margin used</span><strong>{money(state.margin_used)}</strong></div>
        <div><span>Unrealized</span><strong className={state.unrealized_pnl >= 0 ? "positive" : "negative"}>{money(state.unrealized_pnl)}</strong></div>
        <div><span>Today</span><strong className={state.today_pnl_pct >= 0 ? "positive" : "negative"}>{formatPercent(state.today_pnl_pct)}</strong></div>
        <div><span>Fees / funding</span><strong>{money(state.fees_paid)} / {money(state.funding_paid)}</strong></div>
      </div>

      <div className="check-strip">
        {checks.map((check) => (
          <StatusBadge
            key={check.key}
            label={`${check.label}: ${check.status}`}
            tone={check.status === "ok" ? "green" : check.status === "warn" ? "amber" : "red"}
            dot
          />
        ))}
      </div>

      <div className="futures-terminal okx">
        <section className="card futures-chart-card">
          <div className="futures-market-header">
            <select
              className="futures-symbol-select"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
            >
              {(market.data?.quotes ?? []).map((item) => (
                <option key={item.symbol} value={item.symbol}>{item.symbol}</option>
              ))}
            </select>
            <div className="futures-price-block">
              <strong className={change >= 0 ? "positive" : "negative"}>{formatPrice(mark)}</strong>
              <span className={change >= 0 ? "positive" : "negative"}>
                {formatPercent(change)} 24h
              </span>
            </div>
            <div className="futures-stat-inline">
              <span>Mark <strong>{formatPrice(mark)}</strong></span>
              <span>Funding <strong>{formatPercent((quote?.funding_rate ?? 0) * 100, 4)}</strong></span>
              <span>24h vol <strong>{formatCompact(quote?.quote_volume ?? 0)}</strong></span>
            </div>
            <div className="timeframe-toggle">
              {TIMEFRAMES.map((item) => (
                <button
                  key={item.label}
                  className={`tb-btn ${intervalLabel === item.label ? "active" : ""}`}
                  onClick={() => setIntervalLabel(item.label)}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <FuturesChart
            candles={chartCandles}
            livePrice={mark || null}
            intervalSeconds={interval.seconds}
            symbol={symbol}
            markers={chartMarkers}
            brackets={chartBrackets}
            onMarkerClick={(id) => {
              setSelectedTradeId(id);
              setActiveTab("trades");
            }}
          />
          {candles.error && !isOneSecond ? <div className="notice error chart-error">{candles.error}</div> : null}
          {ticks.error && isOneSecond ? <div className="notice error chart-error">{ticks.error}</div> : null}
          <div className="chart-foot">
            <span>{chartCount} {isOneSecond ? "ticks" : "candles"}</span>
            <span>Mark updated {formatTime(quote?.updated_at ?? null)}</span>
            <span>{quote?.age_seconds != null ? `${quote.age_seconds.toFixed(1)}s old` : "waiting for mark"}</span>
          </div>
        </section>

        <section className="card futures-orderbook-card">
          <div className="card-heading">
            <div>
              <div className="eyebrow">ORDER BOOK</div>
              <h2>{symbol}</h2>
            </div>
            <span className="muted">{orderBook.data?.bids.length ?? 0} levels</span>
          </div>
          <OrderBook data={orderBook.data} />
        </section>

        <section className="card futures-ticket-card">
          <div className="ticket-title">
            <strong>Trade</strong>
            <span>Isolated margin</span>
          </div>
          <div className="side-toggle">
            <button
              className={`button side-long ${side === "long" ? "active" : ""}`}
              onClick={() => setSide("long")}
            >
              Buy / Long
            </button>
            <button
              className={`button side-short ${side === "short" ? "active" : ""}`}
              onClick={() => setSide("short")}
            >
              Sell / Short
            </button>
          </div>
          <div className="ticket-type-row">
            <span className="active">Market</span>
            <span>{symbol}</span>
          </div>
          <div className="futures-ticket-grid compact">
            <label className="field">
              <span>Margin (USDT)</span>
              <input
                className="ticket-input"
                type="number"
                min="10"
                step="10"
                value={margin}
                onChange={(event) => setMargin(event.target.value)}
              />
            </label>
            <label className="field">
              <span>Leverage</span>
              <select
                className="select-input"
                value={leverage}
                onChange={(event) => setLeverage(event.target.value)}
              >
                {Array.from({ length: Math.floor(state.max_leverage) }, (_, index) => index + 1).map(
                  (value) => (
                    <option key={value} value={value}>{value}x</option>
                  ),
                )}
              </select>
            </label>
            <label className="field">
              <span>Stop price</span>
              <input
                className="ticket-input"
                type="number"
                step="any"
                placeholder={requiresStop ? "required" : "optional"}
                value={stop}
                onChange={(event) => setStop(event.target.value)}
              />
            </label>
            <label className="field">
              <span>Take profit</span>
              <input
                className="ticket-input"
                type="number"
                step="any"
                placeholder="optional"
                value={takeProfit}
                onChange={(event) => setTakeProfit(event.target.value)}
              />
            </label>
          </div>
          <div className="estimate-box compact">
            <div><span>Notional</span><strong>{money(estimatedNotional)}</strong></div>
            <div><span>Qty</span><strong>{estimatedQuantity.toFixed(6)}</strong></div>
            <div><span>Liq.</span><strong>{estimatedLiquidation ? formatPrice(estimatedLiquidation) : "—"}</strong></div>
            <div><span>Fee</span><strong>{money(estimatedNotional * state.taker_fee_pct / 100)}</strong></div>
          </div>
          <div className="ticket-available">
            <span>Available</span><strong>{money(state.available_margin)} USDT</strong>
          </div>
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={autoPaper}
              onChange={(event) => setAutoPaper(event.target.checked)}
            />
            <span>Auto-paper fill</span>
          </label>
          <button
            className={`futures-submit ${side}`}
            disabled={busy !== null || !quote || requiresStop}
            onClick={() => void submit(autoPaper)}
          >
            {busy === (autoPaper ? "quick" : "queue")
              ? "Working…"
              : autoPaper
                ? `${side === "long" ? "Buy / Long" : "Sell / Short"} now`
                : `Queue ${side}`}
          </button>
          {requiresStop ? <div className="ticket-warning">Stop required at 10x or higher.</div> : null}
          <div className="ticket-details">
            <span>Index price</span>
            <strong>{formatPrice(quote?.index_price ?? null)}</strong>
            <span>Next funding</span>
            <strong>{formatTime(quote?.next_funding_time ?? null)}</strong>
            <span>24h volume</span>
            <strong>{formatCompact(quote?.quote_volume ?? 0)}</strong>
            <span>Maintenance margin</span>
            <strong>{maintenance.toFixed(2)}%</strong>
            <span>Max leverage</span>
            <strong>{state.max_leverage}x</strong>
            <span>Risk / trade</span>
            <strong>{Number(risk.data?.limits.risk_per_trade_pct ?? 0).toFixed(2)}%</strong>
            <span>Daily stop</span>
            <strong>{Number(risk.data?.limits.daily_loss_limit_pct ?? 0).toFixed(2)}%</strong>
            <span>Max positions</span>
            <strong>{state.max_positions}</strong>
          </div>
          <p className="footnote">Paper fills use mark price + slippage.</p>
        </section>
      </div>

      <section className="card futures-bottom-card">
        <div className="futures-tab-bar">
          {[
            ["positions", `Positions (${state.positions.length})`],
            ["orders", `Open orders (${pending.length})`],
            ["history", `Order history (${recent.length})`],
            ["signals", `Signals (${tradeableSignals.length})`],
            ["trades", `Trades (${trades.length})`],
            ["bots", `Bots (${bots.data?.bots.length ?? 3})`],
          ].map(([key, label]) => (
            <button
              key={key}
              className={`futures-tab ${activeTab === key ? "active" : ""}`}
              onClick={() => setActiveTab(key as TabKey)}
            >
              {label}
            </button>
          ))}
          <span className="futures-tab-balance">Equity {money(state.equity)}</span>
        </div>

        {activeTab === "positions" ? (
          state.positions.length ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Asset</th><th>Side</th><th>Entry</th><th>Mark</th><th>Liq.</th>
                    <th>Margin</th><th>ROE</th><th>uPnL</th><th>Funding</th><th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {state.positions.map((position) => (
                    <tr key={position.id}>
                      <td><strong>{position.symbol}</strong><div className="muted table-note">{position.leverage}x</div></td>
                      <td><StatusBadge label={titleCase(position.side)} tone={toneForBias(position.side)} /></td>
                      <td className="numeric">{formatPrice(position.entry_price)}</td>
                      <td className="numeric">{formatPrice(position.mark_price)}</td>
                      <td className="numeric">{formatPrice(position.liquidation_price)}</td>
                      <td className="numeric">{money(position.margin)}</td>
                      <td className={`numeric ${position.roe_pct >= 0 ? "positive" : "negative"}`}>{formatPercent(position.roe_pct, 1)}</td>
                      <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>{money(position.unrealized_pnl)}</td>
                      <td className="numeric">{money(position.funding_accrued)}</td>
                      <td>
                        <button
                          className="button secondary"
                          disabled={busy !== null}
                          onClick={() => void act(`close-${position.id}`, () => sendJson<FuturesActionResponse>(`/api/futures/positions/${position.id}/close`, "POST"))}
                        >
                          Close
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="empty-state">No open positions. Capital is ready.</div>
        ) : null}

        {activeTab === "orders" ? (
          pending.length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Asset</th><th>Side</th><th>Margin</th><th>Lev.</th><th>Stop</th><th>TP</th><th>Action</th></tr></thead>
                <tbody>
                  {pending.map((order) => (
                    <tr key={order.id}>
                      <td><strong>{order.symbol}</strong></td>
                      <td><StatusBadge label={titleCase(order.side)} tone={toneForBias(order.side)} /></td>
                      <td className="numeric">{money(order.margin)}</td>
                      <td className="numeric">{order.leverage}x</td>
                      <td className="numeric">{formatPrice(order.stop_price)}</td>
                      <td className="numeric">{formatPrice(order.take_profit_price)}</td>
                      <td>
                        <div className="button-row">
                          <button className="button approve" disabled={busy !== null} onClick={() => void act(`approve-${order.id}`, () => sendJson<FuturesActionResponse>(`/api/futures/orders/${order.id}/approve`, "POST"))}>Approve</button>
                          <button className="button secondary" disabled={busy !== null} onClick={() => void act(`reject-${order.id}`, () => sendJson<FuturesActionResponse>(`/api/futures/orders/${order.id}/reject?reason=${encodeURIComponent("Rejected in futures dashboard")}`, "POST"))}>Reject</button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="empty-state">No pending futures orders.</div>
        ) : null}

        {activeTab === "history" ? (
          recent.length ? (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Asset</th><th>Side</th><th>Status</th><th>Margin</th><th>Fill</th><th>Fee</th><th>Created</th><th>Reason</th></tr></thead>
                <tbody>
                  {recent.map((order) => (
                    <tr key={order.id}>
                      <td>{order.symbol}</td><td>{titleCase(order.side)}</td>
                      <td><StatusBadge label={titleCase(order.status)} tone={order.status === "filled" ? "green" : order.status === "rejected" ? "red" : "gray"} /></td>
                      <td className="numeric">{money(order.margin)}</td>
                      <td className="numeric">{formatPrice(order.fill_price)}</td>
                      <td className="numeric">{money(order.fee)}</td>
                      <td>{formatTime(order.created_at)}</td>
                      <td className="muted">{order.rejection_reason ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="empty-state">No futures order history.</div>
        ) : null}

        {activeTab === "signals" ? (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Asset</th><th>Side</th><th>3-class</th><th>TF</th><th>Score</th><th>Margin</th><th>Stop</th><th>TP</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {(signals.data?.rows ?? []).map((row) => (
                  <tr key={row.symbol}>
                    <td><strong>{row.symbol}</strong></td>
                    <td><StatusBadge label={titleCase(row.side)} tone={toneForBias(row.side)} /></td>
                    <td>
                      {row.p_long != null && row.p_short != null ? (
                        <>
                          <StatusBadge
                            label={titleCase(row.model_direction ?? "neutral")}
                            tone={row.model_direction === "long" ? "green" : row.model_direction === "short" ? "red" : "gray"}
                          />
                          <div className="muted table-note">
                            L {(row.p_long * 100).toFixed(0)}% · S {(row.p_short * 100).toFixed(0)}%
                          </div>
                        </>
                      ) : "—"}
                    </td>
                    <td>{row.timeframe}</td>
                    <td className="numeric">{formatScore(row.composite)}</td>
                    <td className="numeric">{money(row.margin)}</td>
                    <td className="numeric">{formatPrice(row.stop_price)}</td>
                    <td className="numeric">{formatPrice(row.take_profit_price)}</td>
                    <td>
                      <StatusBadge label={row.tradeable ? "Ready" : "Blocked"} tone={row.tradeable ? "green" : "amber"} />
                      {row.blockers.length ? <div className="muted table-note">{row.blockers[0]}</div> : null}
                    </td>
                    <td>
                      <div className="button-row">
                        <button className="button secondary" onClick={() => loadSignal(row)}>Use</button>
                        <button className="button approve" disabled={busy !== null || !row.tradeable} onClick={() => void queueSignal(row)}>Queue</button>
                      </div>
                    </td>
                  </tr>
                ))}
                {signals.data?.rows.length === 0 ? <tr><td colSpan={10}><div className="empty-state">No futures signals yet.</div></td></tr> : null}
              </tbody>
            </table>
          </div>
        ) : null}

        {activeTab === "trades" ? (
          <div className="futures-trades-panel">
            <div className="futures-trades-toolbar">
              <select value={tradeBotFilter} onChange={(event) => setTradeBotFilter(event.target.value)}>
                <option value="all">All bots</option>
                {(bots.data?.bots ?? []).map((bot) => (
                  <option key={bot.key} value={bot.key}>{bot.name}</option>
                ))}
              </select>
              {(["all", "win", "loss"] as const).map((value) => (
                <button
                  key={value}
                  className={`button ${tradeResultFilter === value ? "active-filter" : "secondary"}`}
                  onClick={() => setTradeResultFilter(value)}
                >
                  {titleCase(value)}
                </button>
              ))}
              <button className="button secondary" onClick={exportTradesCsv} disabled={!filteredTrades.length}>
                Export CSV
              </button>
            </div>

            {selectedTrade ? (
              <div className="trade-detail-card">
                <div className="trade-detail-head">
                  <div>
                    <strong>{selectedTrade.account_name} · {selectedTrade.symbol}</strong>
                    <div className="muted table-note">
                      {titleCase(selectedTrade.side)} · {formatTime(selectedTrade.entry_time)} →{" "}
                      {formatTime(selectedTrade.exit_time)}
                    </div>
                  </div>
                  <button className="button secondary" onClick={() => setSelectedTradeId(null)}>Close</button>
                </div>
                <div className="trade-detail-grid">
                  <span>Entry</span><strong>{formatPrice(selectedTrade.entry_price)}</strong>
                  <span>Exit</span><strong>{formatPrice(selectedTrade.exit_price)}</strong>
                  <span>Size</span><strong>{selectedTrade.quantity.toFixed(4)}</strong>
                  <span>Margin</span><strong>{money(selectedTrade.margin)}</strong>
                  <span>Leverage</span><strong>{selectedTrade.leverage}x</strong>
                  <span>Stop / TP</span><strong>{formatPrice(selectedTrade.stop_price)} / {formatPrice(selectedTrade.take_profit_price)}</strong>
                  <span>Fees / funding</span><strong>{money(selectedTrade.fees)} / {money(selectedTrade.funding)}</strong>
                  <span>P&L</span><strong className={selectedTrade.pnl >= 0 ? "positive" : "negative"}>{money(selectedTrade.pnl)}</strong>
                  <span>Return</span><strong className={selectedTrade.return_pct >= 0 ? "positive" : "negative"}>{formatPercent(selectedTrade.return_pct, 2)}</strong>
                  <span>Exit reason</span><strong>{titleCase(selectedTrade.exit_reason)}</strong>
                  <span>Entry / exit mode</span><strong>{titleCase(selectedTrade.entry_mode)} / {titleCase(selectedTrade.exit_mode || "taker")}</strong>
                  <span>EV net edge</span><strong>{selectedTrade.ev_net_edge_pct.toFixed(3)}%</strong>
                  <span>EV cost</span><strong>{selectedTrade.ev_cost_pct.toFixed(3)}%</strong>
                  <span>TP / cost</span><strong>{selectedTrade.ev_tp_cost_multiple.toFixed(2)}x</strong>
                  <span>Confidence</span><strong>{formatPercent(selectedTrade.confidence * 100, 1)}</strong>
                  <span>Bracket</span><strong className="mono">{selectedTrade.bracket_id || "legacy"}</strong>
                </div>
                <p className="muted table-note">{selectedTrade.reason}</p>
                {selectedTrade.ev_reason ? <p className="muted table-note">EV: {selectedTrade.ev_reason}</p> : null}
              </div>
            ) : null}

            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Exit time</th><th>Bot</th><th>Asset</th><th>Side</th><th>Entry</th><th>Exit</th>
                    <th>P&L</th><th>Return</th><th>Fees</th><th>Exit reason</th><th></th>
                  </tr>
                </thead>
                <tbody>
                  {filteredTrades.map((trade) => {
                    const key = tradeKey(trade);
                    return (
                      <tr key={key} className="clickable-row" onClick={() => setSelectedTradeId(key)}>
                        <td>{formatTime(trade.exit_time)}</td>
                        <td>{trade.account_name}</td>
                        <td><strong>{trade.symbol}</strong></td>
                        <td><StatusBadge label={titleCase(trade.side)} tone={toneForBias(trade.side)} /></td>
                        <td className="numeric">{formatPrice(trade.entry_price)}</td>
                        <td className="numeric">{formatPrice(trade.exit_price)}</td>
                        <td className={`numeric ${trade.pnl >= 0 ? "positive" : "negative"}`}>{money(trade.pnl)}</td>
                        <td className={`numeric ${trade.return_pct >= 0 ? "positive" : "negative"}`}>{formatPercent(trade.return_pct, 2)}</td>
                        <td className="numeric">{money(trade.fees)}</td>
                        <td>{titleCase(trade.exit_reason)}</td>
                        <td><button className="button secondary" onClick={(event) => { event.stopPropagation(); setSelectedTradeId(key); }}>View</button></td>
                      </tr>
                    );
                  })}
                  {filteredTrades.length === 0 ? (
                    <tr><td colSpan={11}><div className="empty-state">No closed bot trades for {symbol}.</div></td></tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        {activeTab === "bots" ? (
          <div className="futures-bots">
            <div className="futures-telemetry">
              {(bots.data?.bots ?? []).map((bot) => (
                <div key={bot.key}>
                  <strong>{bot.name}</strong>
                  <span>Today <b className={bot.today_pnl >= 0 ? "positive" : "negative"}>{money(bot.today_pnl)}</b></span>
                  <span>Win <b>{formatPercent(bot.win_rate, 1)}</b> / BE <b>{formatPercent(bot.break_even_win_rate, 1)}</b></span>
                  <span>PF <b>{bot.profit_factor ? formatScore(bot.profit_factor) : "—"}</b></span>
                  <span>Fee/trade <b>{money(bot.average_fee)}</b></span>
                  <span>Maker <b>{formatPercent(bot.maker_fill_rate, 0)}</b></span>
                  <span>EV rejects <b className="negative">{bot.ev_rejected}</b></span>
                </div>
              ))}
              <div className="muted">
                Stream p95 {streaming.data?.latency_ms.p95?.toFixed(0) ?? "—"} ms ·{" "}
                {streaming.data?.stale_symbols.length ? `${streaming.data.stale_symbols.length} stale` : "fresh"} ·{" "}
                {streaming.data?.recorder?.rows.toLocaleString() ?? 0} recorded rows
              </div>
            </div>
            {(bots.data?.bots ?? []).map((bot) => (
              <div className={`futures-bot ${bot.enabled ? "running" : ""}`} key={bot.key}>
                <div className="futures-bot-head">
                  <div>
                    <strong>{bot.name}</strong>
                    <div className="muted table-note">
                      {titleCase(bot.strategy.replace("_", " "))} · {bot.model_version ?? "rules only"}
                    </div>
                  </div>
                  <StatusBadge
                    label={bot.enabled ? "Running" : "Stopped"}
                    tone={bot.enabled ? "green" : "gray"}
                    dot
                  />
                </div>
                <div className="futures-bot-config">
                  <label>
                    Timeframe
                    <select
                      value={bot.timeframe}
                      disabled={busy !== null}
                      onChange={(event) => void changeBotTimeframe(bot, event.target.value)}
                    >
                      {["1s", "1m", "5m", "15m", "30m", "1h"].map((timeframe) => (
                        <option key={timeframe} value={timeframe}>{timeframe}</option>
                      ))}
                    </select>
                  </label>
                  <span className="muted">{bot.plan.scan}</span>
                </div>
                <div className="futures-bot-plan">
                  <div><span>Entry</span><strong>{bot.plan.entry}</strong></div>
                  <div><span>Stop</span><strong>{bot.plan.stop}</strong></div>
                  <div><span>Take profit</span><strong>{bot.plan.take_profit}</strong></div>
                  <div><span>Max hold</span><strong>{bot.plan.max_hold}</strong></div>
                  <div><span>Risk</span><strong>{bot.plan.risk_pct}% · {bot.plan.leverage}x</strong></div>
                  <div><span>EV gate</span><strong>{bot.plan.ev_gate}</strong></div>
                  <div><span>Execution</span><strong>{titleCase(bot.plan.execution.replace(/_/g, " "))}</strong></div>
                </div>
                <div className="futures-bot-metrics">
                  <span>Equity <strong>{money(bot.equity)}</strong></span>
                  <span>
                    Net{" "}
                    <strong className={bot.net_profit >= 0 ? "positive" : "negative"}>
                      {money(bot.net_profit)}
                    </strong>
                  </span>
                  <span>Win <strong>{formatPercent(bot.win_rate, 1)}</strong></span>
                  <span>PF <strong>{bot.profit_factor ? formatScore(bot.profit_factor) : "—"}</strong></span>
                  <span>DD <strong className="negative">{formatPercent(bot.max_drawdown_pct)}</strong></span>
                  <span>Trades <strong>{bot.trades}</strong></span>
                </div>
                <div className="muted table-note">
                  Last scan {formatTime(bot.last_scan_at)} · {bot.last_signal_count} qualifying
                  {bot.enabled && bot.last_signal_count === 0 ? " · waiting for an A+ setup" : ""}
                </div>
                {bot.enabled && bot.last_signal_count === 0 && bot.best_technical && bot.timeframe !== "1s" ? (
                  <div className="muted table-note">
                    Best tech {bot.best_technical.symbol} {bot.best_technical.score.toFixed(2)} / needs{" "}
                    {bot.best_technical.required.toFixed(2)} · score ≥{" "}
                    {bot.best_technical.entry_threshold.toFixed(2)}
                    {bot.required_probability_long > 0
                      ? ` · model P(long) ≥ ${bot.required_probability_long.toFixed(2)}`
                      : ""}
                  </div>
                ) : null}
                {bot.open_positions.length ? (
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr><th>Asset</th><th>Side</th><th>Entry</th><th>Mark</th><th>Stop</th><th>TP</th><th>uPnL</th></tr>
                      </thead>
                      <tbody>
                        {bot.open_positions.slice(0, 5).map((position) => (
                          <tr key={position.id}>
                            <td>{position.symbol}</td>
                            <td>{titleCase(position.side)}</td>
                            <td className="numeric">{formatPrice(position.entry_price)}</td>
                            <td className="numeric">{formatPrice(position.mark_price)}</td>
                            <td className="numeric">{formatPrice(position.stop_price)}</td>
                            <td className="numeric">{formatPrice(position.take_profit_price)}</td>
                            <td className={`numeric ${position.unrealized_pnl >= 0 ? "positive" : "negative"}`}>
                              {money(position.unrealized_pnl)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : <div className="muted table-note">No open bot positions.</div>}
                <div className="button-row">
                  <button
                    className={`button ${bot.enabled ? "secondary" : "approve"}`}
                    disabled={busy !== null}
                    onClick={() => void toggleBot(bot)}
                  >
                    {busy === `bot-${bot.key}` ? "Working…" : bot.enabled ? "Stop bot" : "Start bot"}
                  </button>
                  <button
                    className="button secondary"
                    disabled={busy !== null}
                    onClick={() => void useBotSignal(bot)}
                  >
                    {busy === `bot-signal-${bot.key}` ? "Loading…" : "Use top signal"}
                  </button>
                </div>
              </div>
            ))}
            {!bots.data?.bots.length ? <div className="empty-state">Bot accounts loading…</div> : null}
          </div>
        ) : null}
      </section>
    </div>
  );
}
