"use client";

import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { CalibrationBucket } from "@/lib/model-calibration";

interface CalibrationChartProps {
  buckets: CalibrationBucket[];
  height?: number;
}

interface TooltipPayloadItem {
  payload?: {
    label: string;
    predictedPct: number;
    actualPct: number;
    count: number;
  };
}

function CalibrationTooltip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: TooltipPayloadItem[];
}) {
  if (!active || !payload?.length || !payload[0].payload) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-zinc-700 bg-zinc-900/95 px-3 py-2 text-xs shadow-xl">
      <p className="font-semibold text-zinc-200">{d.label} bucket</p>
      <p className="mt-1 font-mono tabular-nums text-zinc-400">
        Predicted: <span className="text-sky-400">{d.predictedPct}%</span>
      </p>
      <p className="font-mono tabular-nums text-zinc-400">
        Actual: <span className="text-emerald-400">{d.actualPct}%</span>
      </p>
      <p className="mt-0.5 font-mono tabular-nums text-zinc-500">{d.count} games</p>
    </div>
  );
}

export function CalibrationChart({ buckets, height = 240 }: CalibrationChartProps) {
  const data = buckets
    .filter((b) => b.count > 0)
    .map((b) => ({
      label: b.label,
      predictedPct: Math.round(b.avgPredicted * 1000) / 10,
      actualPct: Math.round(b.actualRate * 1000) / 10,
      count: b.count,
    }));

  if (data.length === 0) {
    return (
      <p className="py-10 text-center text-sm text-zinc-500">
        Not enough decided games to plot calibration yet.
      </p>
    );
  }

  return (
    <div className="w-full" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={data} margin={{ top: 10, right: 16, bottom: 0, left: -12 }}>
          <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
            tickLine={false}
            axisLine={{ stroke: "var(--border)" }}
          />
          <YAxis
            domain={[0, 100]}
            unit="%"
            tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            width={44}
          />
          <Tooltip content={<CalibrationTooltip />} cursor={{ fill: "rgba(255,255,255,0.04)" }} />
          <Bar
            dataKey="actualPct"
            name="Actual win %"
            fill="#10b981"
            fillOpacity={0.75}
            radius={[6, 6, 0, 0]}
            maxBarSize={48}
          />
          <Line
            type="monotone"
            dataKey="predictedPct"
            name="Predicted %"
            stroke="#38bdf8"
            strokeWidth={2}
            dot={{ r: 4, fill: "#38bdf8", strokeWidth: 0 }}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}
