"use client";

import { useEffect, useState } from "react";
import { api, formatINR, getActiveBusinessId, getToken } from "@/lib/api";

type Overview = Awaited<ReturnType<typeof api.getNotifications>>;

export function NotificationBar() {
  const [bizId, setBizId] = useState<string | null>(null);
  const [data, setData] = useState<Overview | null>(null);
  const [open, setOpen] = useState(false);

  const [waNumber, setWaNumber] = useState("");
  const [dailyEnabled, setDailyEnabled] = useState(true);
  const [reportTime, setReportTime] = useState("20:00");
  const [reportLang, setReportLang] = useState<"en" | "hi">("en");
  const [saving, setSaving] = useState(false);
  const [sending, setSending] = useState(false);
  const [statusMsg, setStatusMsg] = useState("");

  async function loadOverview(id: string) {
    try {
      const res = await api.getNotifications(id);
      setData(res);
      setWaNumber(res.preference.whatsapp_number || "");
      setDailyEnabled(res.preference.daily_whatsapp_enabled);
      setReportTime(res.preference.report_time_ist || "20:00");
      setReportLang(res.preference.language === "hi" ? "hi" : "en");
    } catch {
      // Ignore if business has no data yet
    }
  }

  useEffect(() => {
    if (!getToken()) return;
    let active = true;
    (async () => {
      let id = getActiveBusinessId();
      try {
        const list = await api.listBusinesses();
        if (!active) return;
        if (list.length === 0) {
          if (typeof window !== "undefined") localStorage.removeItem("fos_biz_id");
          return;
        }
        if (!id || !list.some((b) => b.id === id)) {
          id = list[0].id;
          if (typeof window !== "undefined") localStorage.setItem("fos_biz_id", id);
        }
        setBizId(id);
        await loadOverview(id);
      } catch {
        // ignore if unauthenticated
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  if (!bizId || !data) return null;

  const tm = data.trend_markers;
  const netPositive = tm.day_net_inr >= 0;
  const deltaSign = tm.inflow_delta_pct > 0 ? "+" : "";

  async function handleSavePrefs(e: React.FormEvent) {
    e.preventDefault();
    if (!bizId) return;
    setSaving(true);
    setStatusMsg("");
    try {
      await api.updateNotificationPreferences(bizId, {
        whatsapp_number: waNumber.trim(),
        daily_whatsapp_enabled: dailyEnabled,
        report_time_ist: reportTime,
        language: reportLang,
      });
      await loadOverview(bizId);
      setStatusMsg("Daily WhatsApp preferences saved.");
    } catch (err: unknown) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to save preferences.");
    } finally {
      setSaving(false);
    }
  }

  async function handleSendNow() {
    if (!bizId) return;
    setSending(true);
    setStatusMsg("");
    try {
      const res = await api.sendDailyWhatsapp(bizId);
      await loadOverview(bizId);
      if (res.delivery_status === "sent") {
        setStatusMsg("Daily trend report sent directly to WhatsApp.");
      } else {
        setStatusMsg("Daily report generated & logged. Opening WhatsApp share link...");
        window.open(res.wa_me_url, "_blank", "noopener,noreferrer");
      }
    } catch (err: unknown) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to dispatch WhatsApp report.");
    } finally {
      setSending(false);
    }
  }

  async function handleDownloadDoc() {
    if (!bizId) return;
    try {
      const blob = await api.downloadDailyReportBlob(bizId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `founderos-daily-report-${tm.latest_tx_date}.html`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setStatusMsg("Could not download report document.");
    }
  }

  async function handleMarkRead(logId: string) {
    if (!bizId) return;
    try {
      await api.markNotificationRead(bizId, logId);
      await loadOverview(bizId);
    } catch {
      // ignore
    }
  }

  return (
    <>
      <div className="border-t border-zinc-800/80 bg-[#0b0d12]/95">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-1.5 text-[11px] sm:px-6">
          <div className="flex flex-wrap items-center gap-2 text-zinc-300">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-zinc-700 bg-zinc-900 px-2 py-0.5 font-semibold text-zinc-100">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
              Daily Pulse ({tm.latest_tx_date})
            </span>
            <span>
              Day Net:{" "}
              <strong className={netPositive ? "text-emerald-300" : "text-rose-300"}>
                {netPositive ? "▲" : "▼"} {formatINR(tm.day_net_inr)}
              </strong>
            </span>
            <span className="hidden text-zinc-500 sm:inline">•</span>
            <span className="hidden sm:inline">
              Inflow Trend:{" "}
              <strong className="text-zinc-100">
                {deltaSign}
                {tm.inflow_delta_pct}%
              </strong>{" "}
              vs 7d avg
            </span>
            <span className="hidden text-zinc-500 md:inline">•</span>
            <span className="hidden md:inline">
              Health: <strong className="text-zinc-100">{tm.health_score}/100</strong>
            </span>
            {tm.overdue_count > 0 && (
              <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-amber-300">
                {tm.overdue_count} Overdue ({formatINR(tm.overdue_total_inr)})
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-100 transition hover:border-zinc-500 hover:bg-zinc-800"
            >
              <span>WhatsApp Report</span>
              {data.preference.whatsapp_number ? (
                <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                  {data.preference.daily_whatsapp_enabled ? `${data.preference.report_time_ist} IST` : "Paused"}
                </span>
              ) : (
                <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-[10px] text-zinc-300">Connect</span>
              )}
              {data.unread_count > 0 && (
                <span className="inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-zinc-100 px-1 text-[10px] font-bold text-zinc-950">
                  {data.unread_count}
                </span>
              )}
            </button>
          </div>
        </div>
      </div>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-zinc-800 bg-[#0b0d12] p-5 shadow-2xl">
            <div className="flex items-start justify-between gap-3 border-b border-zinc-800 pb-3">
              <div>
                <h3 className="text-base font-semibold text-white">
                  Daily Business Notifications &amp; WhatsApp Report
                </h3>
                <p className="text-xs text-zinc-400">
                  {data.business_name} • Day-to-night trend markers &amp; automated report delivery
                </p>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="rounded-lg border border-zinc-800 px-2.5 py-1 text-xs text-zinc-400 hover:bg-zinc-900 hover:text-white"
              >
                Close
              </button>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
                <p className="text-[10px] uppercase text-zinc-400">Day Inflow</p>
                <p className="mt-1 text-sm font-bold text-white">{formatINR(tm.day_inflow_inr)}</p>
              </div>
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
                <p className="text-[10px] uppercase text-zinc-400">Day Outflow</p>
                <p className="mt-1 text-sm font-bold text-white">{formatINR(tm.day_outflow_inr)}</p>
              </div>
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
                <p className="text-[10px] uppercase text-zinc-400">Day Net</p>
                <p className={`mt-1 text-sm font-bold ${netPositive ? "text-emerald-300" : "text-rose-300"}`}>
                  {netPositive ? "▲" : "▼"} {formatINR(tm.day_net_inr)}
                </p>
              </div>
              <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-3">
                <p className="text-[10px] uppercase text-zinc-400">Health Score</p>
                <p className="mt-1 text-sm font-bold text-white">
                  {tm.health_score}/100 ({tm.health_band_label})
                </p>
              </div>
            </div>

            <form onSubmit={handleSavePrefs} className="mt-4 space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/40 p-4">
              <p className="text-xs font-semibold text-zinc-200">WhatsApp Daily Schedule</p>
              <div className="grid gap-3 sm:grid-cols-3">
                <div>
                  <label className="block text-[11px] text-zinc-400">WhatsApp Number</label>
                  <input
                    value={waNumber}
                    onChange={(e) => setWaNumber(e.target.value)}
                    placeholder="+91 9876543210"
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-zinc-400 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-zinc-400">Daily Report Time (IST)</label>
                  <input
                    type="time"
                    value={reportTime}
                    onChange={(e) => setReportTime(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-zinc-400 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-zinc-400">Report Language</label>
                  <select
                    value={reportLang}
                    onChange={(e) => setReportLang(e.target.value === "hi" ? "hi" : "en")}
                    className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-1.5 text-xs text-white focus:border-zinc-400 focus:outline-none"
                  >
                    <option value="en">English</option>
                    <option value="hi">हिन्दी (Hindi)</option>
                  </select>
                </div>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <label className="inline-flex items-center gap-2 text-xs text-zinc-300">
                  <input
                    type="checkbox"
                    checked={dailyEnabled}
                    onChange={(e) => setDailyEnabled(e.target.checked)}
                    className="rounded border-zinc-600 bg-zinc-950"
                  />
                  Enable automatic daily day-to-night WhatsApp report
                </label>
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-lg border border-zinc-600 bg-zinc-100 px-3 py-1.5 text-xs font-bold text-zinc-950 hover:bg-white disabled:opacity-50"
                >
                  {saving ? "Saving..." : "Save Schedule"}
                </button>
              </div>
            </form>

            <div className="mt-4 rounded-xl border border-zinc-800 bg-zinc-950 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs font-semibold text-zinc-200">Today&apos;s WhatsApp Report Preview</p>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleDownloadDoc()}
                    className="rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:border-zinc-500"
                  >
                    Download Report Doc
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSendNow()}
                    disabled={sending}
                    className="rounded-lg bg-emerald-500 px-3 py-1.5 text-xs font-bold text-zinc-950 hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {sending ? "Sending..." : "Send to WhatsApp Now"}
                  </button>
                </div>
              </div>
              <pre className="mt-3 whitespace-pre-wrap rounded-lg border border-zinc-800/80 bg-zinc-900/50 p-3 font-sans text-xs leading-relaxed text-zinc-200">
                {data.report_preview}
              </pre>
            </div>

            {statusMsg && (
              <p className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
                {statusMsg}
              </p>
            )}

            {data.logs.length > 0 && (
              <div className="mt-4 space-y-2">
                <p className="text-xs font-semibold text-zinc-300">Recent Daily Notifications</p>
                {data.logs.slice(0, 5).map((log) => (
                  <div
                    key={log.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-900/50 px-3 py-2 text-xs"
                  >
                    <div>
                      <p className="font-medium text-zinc-200">{log.title}</p>
                      <p className="text-[11px] text-zinc-400">
                        Status: {log.delivery_status} • {new Date(log.created_at).toLocaleString("en-IN")}
                      </p>
                    </div>
                    {log.delivery_status !== "read" && (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(log.id)}
                        className="rounded border border-zinc-700 px-2 py-1 text-[11px] text-zinc-300 hover:border-zinc-500"
                      >
                        Mark Read
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </>
  );
}
