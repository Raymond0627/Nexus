import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { CandlePoint } from "../types";
import { formatChartTime, formatPrice } from "../format";

export function PriceChart({ points }: { points: CandlePoint[] }) {
  if (!points.length) {
    return (
      <div className="empty-state">
        No candles for this asset/timeframe yet. Run the download command.
      </div>
    );
  }

  return (
    <div className="chart-wrap">
      <ResponsiveContainer width="100%" height={340}>
        <ComposedChart data={points} margin={{ top: 12, right: 16, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id="closeFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#0ecb81" stopOpacity={0.22} />
              <stop offset="100%" stopColor="#0ecb81" stopOpacity={0.01} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke="#232a33" vertical={false} />
          <XAxis
            dataKey="time"
            tickFormatter={formatChartTime}
            minTickGap={48}
            tick={{ fill: "#848e9c", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            domain={["auto", "auto"]}
            tickFormatter={(value) => formatPrice(Number(value))}
            width={74}
            tick={{ fill: "#848e9c", fontSize: 11 }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            labelFormatter={(value) => new Date(String(value)).toLocaleString()}
            formatter={(value) => formatPrice(Number(value))}
            contentStyle={{
              borderRadius: 10,
              border: "1px solid #2b3139",
              background: "#1e2329",
              color: "#eaecef",
              boxShadow: "0 10px 30px rgba(0, 0, 0, 0.35)",
              fontSize: 12,
            }}
          />
          <Legend wrapperStyle={{ fontSize: 12, color: "#848e9c" }} />
          <Area
            type="monotone"
            dataKey="close"
            name="Close"
            stroke="#0ecb81"
            fill="url(#closeFill)"
            strokeWidth={2}
            dot={false}
            connectNulls
          />
          <Line
            type="monotone"
            dataKey="ema_20"
            name="EMA 20"
            stroke="#3b82f6"
            strokeWidth={1.2}
            dot={false}
            connectNulls
          />
          <Line
            type="monotone"
            dataKey="ema_50"
            name="EMA 50"
            stroke="#fcd535"
            strokeWidth={1.2}
            dot={false}
            connectNulls
          />
          <Line
            type="monotone"
            dataKey="ema_200"
            name="EMA 200"
            stroke="#a78bfa"
            strokeWidth={1.2}
            dot={false}
            connectNulls
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
