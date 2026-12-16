"use client";

import { useState } from "react";
import { ForecastDay, formatINR } from "@/lib/api";

export function CashRangeChart({
  series,
  highConfidenceDays = 21,
}: {
  series: ForecastDay[];
  highConfidenceDays?: number;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [mode, setMode] = useState<"balance" | "flows">("balance");

  if (!series.length) {
    return (
      <div className="flex h-64 items-center justify-center rounded-xl border border-dashed border-zinc-800 text-sm text-zinc-500">
        No forecast series available yet.
      </div>
    );
  }

  const width = 840;
  const height = 285;
  const pad = { top: 24, right: 20, bottom: 36, left: 78 };
  const innerW = width - pad.left - pad.right;
  const innerH = height - pad.top - pad.bottom;

  const allVals =
    mode === "balance"
      ? series.flatMap((d) => [d.p10_balance_inr, d.p90_balance_inr, 0])
      : series.flatMap((d) => [d.forecast_inflow_inr, d.forecast_outflow_inr, 0]);
  const minVal = Math.min(...allVals);
  const maxVal = Math.max(...allVals);
  const span = Math.max(1000, maxVal - minVal);
  const yMin = mode === "balance" ? minVal - span * 0.08 : 0;
  const yMax = maxVal + span * 0.1;

  const xScale = (idx: number) =>
    pad.left + (idx / Math.max(1, series.length - 1)) * innerW;
  const yScale = (val: number) =>
    pad.top + ((yMax - val) / Math.max(1, yMax - yMin)) * innerH;

  const basePath = series
    .map((d, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yScale(d.base_balance_inr).toFixed(1)}`)
    .join(" ");

  const areaPoints = [
    ...series.map((d, i) => `${xScale(i).toFixed(1)},${yScale(d.p90_balance_inr).toFixed(1)}`),
    ...[...series].reverse().map((d, revI) => {
      const i = series.length - 1 - revI;
      return `${xScale(i).toFixed(1)},${yScale(d.p10_balance_inr).toFixed(1)}`;
    }),
  ].join(" ");

  const zeroY = yScale(0);
  const hcWidth = xScale(Math.min(series.length - 1, highConfidenceDays - 1)) - pad.left;
  const activeDay = hoverIdx !== null ? series[hoverIdx] : series[0];

  const yTicks = [yMax, (yMax + yMin) / 2, yMin];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-4 text-[11px] text-zinc-400">
          {mode === "balance" ? (
            <>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-0.5 w-4 bg-white" /> Base Balance
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-4 rounded-sm bg-zinc-400/25 border border-zinc-500/40" /> p10–p90 Range
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-0.5 w-4 border-t border-dashed border-rose-400" /> ₹0 Threshold
              </span>
            </>
          ) : (
            <>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-zinc-100" /> Projected Inflow
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-zinc-500" /> Projected Outflow
              </span>
            </>
          )}
        </div>

        <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-900/90 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => setMode("balance")}
            className={`rounded-md px-3 py-1 font-medium transition ${
              mode === "balance" ? "bg-zinc-100 text-zinc-950" : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            Cash Range (p10–p90)
          </button>
          <button
            type="button"
            onClick={() => setMode("flows")}
            className={`rounded-md px-3 py-1 font-medium transition ${
              mode === "flows" ? "bg-zinc-100 text-zinc-950" : "text-zinc-400 hover:text-zinc-100"
            }`}
          >
            Daily Inflow vs Outflow
          </button>
        </div>
      </div>

      <div className="relative rounded-2xl border border-white/10 bg-[#05070c]/90 p-3.5 shadow-inner">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full overflow-visible">
          <defs>
            <linearGradient id="coneGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#cbd5e1" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#64748b" stopOpacity="0.03" />
            </linearGradient>
            <filter id="lineGlow" x="-10%" y="-10%" width="120%" height="120%">
              <feDropShadow dx="0" dy="0" stdDeviation="2.5" floodColor="#e2e8f0" floodOpacity="0.45" />
            </filter>
          </defs>
          {/* Horizontal gridlines */}
          {yTicks.map((tv, i) => (
            <g key={i}>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={yScale(tv)}
                y2={yScale(tv)}
                stroke="#18181b"
                strokeWidth={1}
              />
              <text x={pad.left - 10} y={yScale(tv) + 4} textAnchor="end" className="fill-zinc-500 text-[10px]">
                {formatINR(tv)}
              </text>
            </g>
          ))}

          {/* Days 1-21 High-Confidence Window shading */}
          <rect
            x={pad.left}
            y={pad.top}
            width={Math.max(0, hcWidth)}
            height={innerH}
            fill="rgba(255,255,255,0.035)"
          />
          <line
            x1={pad.left + Math.max(0, hcWidth)}
            x2={pad.left + Math.max(0, hcWidth)}
            y1={pad.top}
            y2={height - pad.bottom}
            stroke="#3f3f46"
            strokeDasharray="3 3"
          />
          <text x={pad.left + 8} y={pad.top + 14} className="fill-zinc-300 text-[10px] font-medium">
            Days 1–{highConfidenceDays}: Higher Confidence Window
          </text>

          {mode === "balance" ? (
            <>
              <line
                x1={pad.left}
                x2={width - pad.right}
                y1={zeroY}
                y2={zeroY}
                stroke="#f43f5e"
                strokeOpacity={0.75}
                strokeWidth={1.2}
                strokeDasharray="4 4"
              />
              <text x={pad.left - 10} y={zeroY + 4} textAnchor="end" className="fill-rose-400 text-[10px] font-semibold">
                ₹0
              </text>

              <polygon points={areaPoints} fill="url(#coneGrad)" />
              <path d={basePath} fill="none" stroke="#f8fafc" strokeWidth={2.5} filter="url(#lineGlow)" />
            </>
          ) : (
            series.map((d, i) => {
              const bw = Math.max(2, innerW / series.length / 2.4);
              const cx = xScale(i);
              const inH = Math.max(0, yScale(0) - yScale(d.forecast_inflow_inr));
              const outH = Math.max(0, yScale(0) - yScale(d.forecast_outflow_inr));
              return (
                <g key={d.day_index}>
                  <rect
                    x={cx - bw}
                    y={yScale(d.forecast_inflow_inr)}
                    width={bw - 0.5}
                    height={inH}
                    fill="#f4f4f5"
                    fillOpacity={0.85}
                    rx={1}
                  />
                  <rect
                    x={cx}
                    y={yScale(d.forecast_outflow_inr)}
                    width={bw - 0.5}
                    height={outH}
                    fill="#52525b"
                    fillOpacity={0.9}
                    rx={1}
                  />
                </g>
              );
            })
          )}

          {/* X axis labels */}
          {[0, 13, 27, 41, series.length - 1].map((idx) =>
            series[idx] ? (
              <text
                key={idx}
                x={xScale(idx)}
                y={height - 10}
                textAnchor="middle"
                className="fill-zinc-500 text-[10px]"
              >
                Day {series[idx].day_index}
              </text>
            ) : null
          )}

          {/* Crosshair & Hover Overlay */}
          {hoverIdx !== null && activeDay && (
            <>
              <line
                x1={xScale(hoverIdx)}
                x2={xScale(hoverIdx)}
                y1={pad.top}
                y2={height - pad.bottom}
                stroke="#71717a"
                strokeWidth={1}
              />
              {mode === "balance" && (
                <circle
                  cx={xScale(hoverIdx)}
                  cy={yScale(activeDay.base_balance_inr)}
                  r={5}
                  fill="#ffffff"
                  stroke="#09090b"
                  strokeWidth={2}
                />
              )}
            </>
          )}

          {series.map((d, i) => (
            <rect
              key={d.day_index}
              x={xScale(i) - innerW / series.length / 2}
              y={pad.top}
              width={innerW / series.length}
              height={innerH}
              fill="transparent"
              className="cursor-crosshair"
              onMouseEnter={() => setHoverIdx(i)}
              onMouseLeave={() => setHoverIdx(null)}
            />
          ))}
        </svg>
      </div>

      {/* Live Telemetry Bar */}
      <div className="grid grid-cols-2 gap-2 rounded-xl border border-zinc-800/90 bg-zinc-900/70 p-3 text-xs sm:grid-cols-5">
        <div>
          <span className="block text-[10px] uppercase tracking-wider text-zinc-500">Selected Day</span>
          <span className="font-semibold text-white tabular-nums">
            Day {activeDay.day_index} ({activeDay.date})
          </span>
        </div>
        <div>
          <span className="block text-[10px] uppercase tracking-wider text-zinc-500">Projected Balance</span>
          <span
            className={`font-semibold tabular-nums ${
              activeDay.base_balance_inr < 0 ? "text-rose-400" : "text-white"
            }`}
          >
            {formatINR(activeDay.base_balance_inr)}
          </span>
        </div>
        <div>
          <span className="block text-[10px] uppercase tracking-wider text-zinc-500">80% Range (p10–p90)</span>
          <span className="text-zinc-300 tabular-nums">
            {formatINR(activeDay.p10_balance_inr)} – {formatINR(activeDay.p90_balance_inr)}
          </span>
        </div>
        <div>
          <span className="block text-[10px] uppercase tracking-wider text-zinc-500">Expected Inflow</span>
          <span className="font-medium text-emerald-400 tabular-nums">
            +{formatINR(activeDay.forecast_inflow_inr)}
          </span>
        </div>
        <div>
          <span className="block text-[10px] uppercase tracking-wider text-zinc-500">Expected Outflow</span>
          <span className="font-medium text-zinc-300 tabular-nums">
            -{formatINR(activeDay.forecast_outflow_inr)}
          </span>
        </div>
      </div>
    </div>
  );
}
