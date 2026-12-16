"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CashRangeChart } from "@/components/CashRangeChart";
import { GroundedChatDrawer } from "@/components/GroundedChatDrawer";
import { NavShell } from "@/components/NavShell";
import {
  api,
  Business,
  clearAuth,
  DashboardData,
  formatINR,
  getActiveBusinessId,
  getToken,
  setActiveBusinessId,
} from "@/lib/api";

const BAND_STYLES: Record<string, string> = {
  "0-40": "border-rose-500/40 bg-rose-500/10 text-rose-300",
  "40-60": "border-amber-500/40 bg-amber-500/10 text-amber-300",
  "60-80": "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
  "80-100": "border-zinc-300/40 bg-zinc-100/10 text-zinc-100",
};

const URGENCY_STYLES: Record<string, string> = {
  critical: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  high: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  medium: "border-zinc-600 bg-zinc-800 text-zinc-200",
  low: "border-zinc-700 bg-zinc-900 text-zinc-400",
};

export default function DashboardPage() {
  const router = useRouter();
  const [data, setData] = useState<DashboardData | null>(null);
  const [businesses, setBusinesses] = useState<Business[]>([]);
  const [haircutPct, setHaircutPct] = useState(10);
  const [actionFilter, setActionFilter] = useState<"all" | "open">("all");
  const [error, setError] = useState("");
  const [updating, setUpdating] = useState(false);

  async function loadDashboard(explicitBizId?: string) {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    try {
      const list = await api.listBusinesses();
      setBusinesses(list);
      if (list.length === 0) {
        router.replace("/onboarding");
        return;
      }
      let bizId = explicitBizId || getActiveBusinessId();
      if (!bizId || !list.some((b) => b.id === bizId)) {
        bizId = list[0].id;
      }
      setActiveBusinessId(bizId);
      const dash = await api.getDashboard(bizId);
      setData(dash);
      setHaircutPct(Math.round(dash.haircut_applied * 100));
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : "Failed to load dashboard";
      if (msg.toLowerCase().includes("credentials") || msg.toLowerCase().includes("expired") || msg.toLowerCase().includes("401")) {
        clearAuth();
        router.replace("/login");
        return;
      }
      setError(msg);
    }
  }

  useEffect(() => {
    loadDashboard();
  }, []);

  async function applyHaircut(pct: number) {
    if (!data) return;
    setHaircutPct(pct);
    setUpdating(true);
    try {
      await api.updateBusiness(data.business.id, { inflow_haircut: pct / 100 });
      const dash = await api.getDashboard(data.business.id);
      setData(dash);
    } finally {
      setUpdating(false);
    }
  }

  async function toggleAction(actionId: string, status: "completed" | "dismissed" | "open") {
    if (!data) return;
    await api.updateActionStatus(data.business.id, actionId, status);
    const dash = await api.getDashboard(data.business.id);
    setData(dash);
  }

  if (error) {
    return (
      <div className="min-h-screen">
        <NavShell />
        <div className="mx-auto max-w-3xl p-8 text-sm text-rose-400">{error}</div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="min-h-screen">
        <NavShell />
        <div className="mx-auto max-w-7xl p-8 text-sm text-zinc-400">Loading cash-flow cockpit...</div>
      </div>
    );
  }

  const visibleActions =
    actionFilter === "open" ? data.actions.filter((a) => a.status === "open") : data.actions;

  const scorePct = Math.max(0, Math.min(100, Math.round(data.health_score)));
  const ringR = 42;
  const ringC = 2 * Math.PI * ringR;
  const ringOffset = ringC * (1 - scorePct / 100);

  return (
    <div className="min-h-screen pb-24">
      <NavShell businessName={data.business.name} />

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {/* Top Control & Business Switcher Bar */}
        <div className="surface-card flex flex-wrap items-center justify-between gap-4 rounded-2xl p-4">
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            {businesses.length > 1 && (
              <select
                value={data.business.id}
                onChange={(e) => loadDashboard(e.target.value)}
                className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-semibold text-white focus:outline-none"
              >
                {businesses.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name} ({b.archetype})
                  </option>
                ))}
              </select>
            )}
            <span className="rounded-full border border-zinc-700 bg-zinc-900 px-3 py-1 text-zinc-200">
              {data.data_coverage_days}d history • {data.confidence_tier.toUpperCase()} confidence
            </span>
            <span className="rounded-full border border-zinc-700 bg-zinc-900 px-3 py-1 text-zinc-300">
              Engine: {data.model_tier}
            </span>
            {data.snaive_risk_flag !== null && (
              <span className="rounded-full border border-zinc-700 bg-zinc-900 px-3 py-1 text-zinc-300">
                364d Benchmark: {data.snaive_risk_flag ? "Risk Flagged" : "Clear"}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-zinc-400">Inflow Haircut Stress-Test:</span>
            {[0, 10, 20, 30].map((p) => (
              <button
                key={p}
                type="button"
                disabled={updating}
                onClick={() => applyHaircut(p)}
                className={`rounded-md border px-2.5 py-1 font-semibold tabular-nums transition ${
                  haircutPct === p
                    ? "border-zinc-200 bg-zinc-100 text-zinc-950"
                    : "border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {p}%
              </button>
            ))}
            <input
              type="range"
              min={0}
              max={30}
              step={5}
              value={haircutPct}
              disabled={updating}
              onChange={(e) => applyHaircut(Number(e.target.value))}
              className="w-20 accent-zinc-100"
            />
          </div>
        </div>

        {/* 4 Executive KPI Cards */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="surface-card group rounded-2xl p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-white/20">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">Opening Cash</span>
              <span className="h-1.5 w-1.5 rounded-full bg-zinc-200" />
            </div>
            <div className="mt-2 text-2xl font-bold text-white tabular-nums">
              {formatINR(data.business.opening_balance_inr)}
            </div>
            <div className="mt-2 flex items-center justify-between text-[11px] text-zinc-400">
              <span>As of {data.as_of_date}</span>
              <svg aria-hidden="true" viewBox="0 0 60 16" className="h-4 w-14 stroke-zinc-300" fill="none" strokeWidth="1.6">
                <path d="M2 12 L16 9 L28 11 L42 5 L58 3" />
              </svg>
            </div>
          </div>

          <div className="surface-card group rounded-2xl p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-white/20">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                56-Day Projected Low
              </span>
              <span className={`h-1.5 w-1.5 rounded-full ${data.lowest_balance_inr < 0 ? "bg-rose-400" : "bg-emerald-400"}`} />
            </div>
            <div
              className={`mt-2 text-2xl font-bold tabular-nums ${
                data.lowest_balance_inr < 0 ? "text-rose-400" : "text-white"
              }`}
            >
              {formatINR(data.lowest_balance_inr)}
            </div>
            <div className="mt-2 flex items-center justify-between text-[11px] text-zinc-400">
              <span>On {data.lowest_balance_date}</span>
              <svg
                aria-hidden="true"
                viewBox="0 0 60 16"
                className={`h-4 w-14 ${data.lowest_balance_inr < 0 ? "stroke-rose-400" : "stroke-emerald-400"}`}
                fill="none"
                strokeWidth="1.6"
              >
                <path d={data.lowest_balance_inr < 0 ? "M2 3 L18 6 L32 9 L46 12 L58 14" : "M2 11 L18 10 L34 7 L48 5 L58 4"} />
              </svg>
            </div>
          </div>

          <div className="surface-card group rounded-2xl p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-white/20">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                Shortfall Early Warning
              </span>
              <span className={`h-1.5 w-1.5 rounded-full ${data.first_shortfall_day ? "bg-amber-400" : "bg-emerald-400"}`} />
            </div>
            <div className="mt-2 text-2xl font-bold text-white tabular-nums">
              {data.first_shortfall_day ? `Day ${data.first_shortfall_day}` : "Clear"}
            </div>
            <span className="mt-2 block text-[11px] text-zinc-400">
              {data.first_shortfall_date ? `Dip starts ${data.first_shortfall_date}` : "No dip below ₹0"}
            </span>
          </div>

          <div className="surface-card group rounded-2xl p-4 transition-all duration-200 hover:-translate-y-0.5 hover:border-white/20">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                Operating Notice
              </span>
              <span className="h-1.5 w-1.5 rounded-full bg-sky-300" />
            </div>
            <div className="mt-2 text-lg font-semibold text-zinc-100">
              {data.high_confidence_window_days}-Day Focus Window
            </div>
            <span className="mt-2 block text-[11px] text-zinc-400">
              Early warning only — not a guarantee
            </span>
          </div>
        </div>

        {/* Hero Bento Grid: 56-Day Cash Range + Action Plan (Left/Center) & Business Health Analyzers (Right) */}
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-6 lg:col-span-2">
            <section className="surface-card rounded-2xl p-5">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-white">56-Day Cash Position Range</h2>
                  <p className="text-xs text-zinc-400">{data.disclaimer}</p>
                </div>
              </div>
              <CashRangeChart series={data.daily_series} highConfidenceDays={data.high_confidence_window_days} />
            </section>

            <section className="surface-card space-y-4 rounded-2xl p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-white">Today &amp; This Week Action Plan</h2>
                  <p className="text-xs text-zinc-400">Ranked by cash impact and shortfall urgency</p>
                </div>
                <div className="inline-flex rounded-lg border border-white/10 bg-zinc-950 p-0.5 text-xs">
                  <button
                    onClick={() => setActionFilter("all")}
                    className={`rounded-md px-3 py-1 font-medium transition ${
                      actionFilter === "all" ? "bg-zinc-100 text-zinc-950" : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    All ({data.actions.length})
                  </button>
                  <button
                    onClick={() => setActionFilter("open")}
                    className={`rounded-md px-3 py-1 font-medium transition ${
                      actionFilter === "open" ? "bg-zinc-100 text-zinc-950" : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    Open ({data.actions.filter((a) => a.status === "open").length})
                  </button>
                </div>
              </div>

              <div className="space-y-3">
                {visibleActions.map((act) => (
                  <div
                    key={act.id}
                    className={`rounded-xl border p-4 transition ${
                      act.status === "completed"
                        ? "border-emerald-500/30 bg-emerald-500/5 opacity-65"
                        : act.status === "dismissed"
                        ? "border-zinc-800 bg-zinc-950/60 opacity-55"
                        : "border-white/10 bg-white/[0.03] hover:border-white/25"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-md bg-zinc-100 px-2 py-0.5 text-[11px] font-bold text-zinc-950">
                          #{act.rank}
                        </span>
                        <span
                          className={`rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            URGENCY_STYLES[act.urgency] || URGENCY_STYLES.medium
                          }`}
                        >
                          {act.urgency}
                        </span>
                        <h3 className="text-sm font-semibold text-white">{act.action_title}</h3>
                      </div>
                      {act.impact_inr > 0 && (
                        <span className="rounded-md border border-white/15 bg-zinc-950 px-2.5 py-0.5 text-xs font-bold text-zinc-100 tabular-nums">
                          Impact: {formatINR(act.impact_inr)}
                        </span>
                      )}
                    </div>

                    <p className="mt-2.5 text-xs leading-relaxed text-zinc-300">
                      {act.grounded_explanation || act.why_summary}
                    </p>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2.5 text-[11px] text-zinc-500">
                      <span>Source: {act.explanation_source}</span>
                      {act.status === "open" ? (
                        <div className="flex gap-2">
                          <button
                            onClick={() => toggleAction(act.id, "completed")}
                            className="rounded-md bg-zinc-100 px-3 py-1 font-semibold text-zinc-950 transition hover:bg-white"
                          >
                            Mark Done
                          </button>
                          <button
                            onClick={() => toggleAction(act.id, "dismissed")}
                            className="rounded-md border border-white/15 px-3 py-1 text-zinc-300 transition hover:bg-white/10"
                          >
                            Dismiss
                          </button>
                        </div>
                      ) : (
                        <button
                          onClick={() => toggleAction(act.id, "open")}
                          className="font-semibold uppercase text-zinc-300 hover:underline"
                        >
                          {act.status} • Reopen
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>

          <section className="surface-card h-fit space-y-5 rounded-2xl p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-bold text-white">Business Health</h2>
              <span
                className={`rounded-full border px-3 py-0.5 text-[11px] font-semibold uppercase ${
                  BAND_STYLES[data.health_band] || "border-zinc-700 text-zinc-300"
                }`}
              >
                Band {data.health_band} • {data.health_band_label}
              </span>
            </div>

            <div className="flex items-center gap-5 rounded-xl border border-white/10 bg-white/[0.02] p-3.5">
              <svg width="104" height="104" viewBox="0 0 104 104" className="shrink-0">
                <circle cx="52" cy="52" r={ringR} fill="none" stroke="#27272a" strokeWidth="9" />
                <circle
                  cx="52"
                  cy="52"
                  r={ringR}
                  fill="none"
                  stroke="#f4f4f5"
                  strokeWidth="9"
                  strokeLinecap="round"
                  strokeDasharray={ringC}
                  strokeDashoffset={ringOffset}
                  transform="rotate(-90 52 52)"
                />
                <text x="52" y="50" textAnchor="middle" className="fill-white text-xl font-extrabold tabular-nums">
                  {scorePct}
                </text>
                <text x="52" y="65" textAnchor="middle" className="fill-zinc-500 text-[10px]">
                  / 100
                </text>
              </svg>

              <div className="text-xs text-zinc-300">
                <div className="font-semibold text-white">
                  Primary Driver: <span className="capitalize">{data.lowest_component}</span>
                </div>
                <p className="mt-1 leading-relaxed text-zinc-400">{data.lowest_component_reason}</p>
              </div>
            </div>

            <div className="space-y-3 border-t border-white/10 pt-4">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                Component Analyzers
              </p>
              {Object.entries(data.components).map(([comp, val]) => (
                <div key={comp}>
                  <div className="flex justify-between text-xs capitalize text-zinc-300">
                    <span>{comp}</span>
                    <span className="font-semibold text-white tabular-nums">
                      {val !== null ? `${Math.round(val * 100)}%` : "Insufficient history"}
                    </span>
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-800/90">
                    <div
                      className="h-full rounded-full bg-gradient-to-r from-zinc-400 to-white transition-all duration-300"
                      style={{ width: `${val !== null ? Math.round(val * 100) : 0}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </main>

      <GroundedChatDrawer businessId={data.business.id} />
    </div>
  );
}
