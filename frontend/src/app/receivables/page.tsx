"use client";

import { useEffect, useState } from "react";
import { NavShell } from "@/components/NavShell";
import { api, formatINR, getActiveBusinessId, InvoiceItem } from "@/lib/api";

export default function ReceivablesPage() {
  const [invoices, setInvoices] = useState<InvoiceItem[]>([]);
  const [filter, setFilter] = useState<"all" | "overdue" | "open" | "paid">("all");
  const [statusMsg, setStatusMsg] = useState("");
  const bizId = getActiveBusinessId();

  async function refresh() {
    if (!bizId) return;
    setInvoices(await api.listInvoices(bizId));
  }

  useEffect(() => {
    refresh();
  }, [bizId]);

  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    if (!f || !bizId) return;
    setStatusMsg("Uploading invoices...");
    try {
      await api.uploadCsv(bizId, "invoices", f);
      await refresh();
      setStatusMsg("Invoices uploaded and forecast updated.");
    } catch (err: unknown) {
      setStatusMsg(err instanceof Error ? err.message : "Upload failed");
    }
  }

  const overdueTotal = invoices
    .filter((i) => i.direction === "receivable" && i.status === "overdue")
    .reduce((s, i) => s + i.outstanding_inr, 0);
  const openRecTotal = invoices
    .filter((i) => i.direction === "receivable" && i.status !== "paid")
    .reduce((s, i) => s + i.outstanding_inr, 0);
  const openPayTotal = invoices
    .filter((i) => i.direction === "payable" && i.status !== "paid")
    .reduce((s, i) => s + i.outstanding_inr, 0);

  const visible = filter === "all" ? invoices : invoices.filter((i) => i.status === filter);

  return (
    <div className="min-h-screen pb-16">
      <NavShell />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">Receivables &amp; Payables Ledger</h1>
            <p className="mt-1 text-xs text-zinc-400">
              Used directly for invoice-driven cash-in timing (solving Review III time-series inflow blind spots).
            </p>
          </div>
          <label className="cursor-pointer rounded-lg bg-zinc-100 px-4 py-2 text-xs font-bold text-zinc-950 transition hover:bg-white">
            Upload Invoices CSV
            <input type="file" accept=".csv" onChange={onUpload} className="hidden" />
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <div className="surface-card rounded-2xl p-4">
            <span className="text-[11px] uppercase tracking-wider text-zinc-500">Overdue Receivables</span>
            <div className="mt-1 text-2xl font-bold text-rose-400 tabular-nums">{formatINR(overdueTotal)}</div>
          </div>
          <div className="surface-card rounded-2xl p-4">
            <span className="text-[11px] uppercase tracking-wider text-zinc-500">Total Open Receivables</span>
            <div className="mt-1 text-2xl font-bold text-white tabular-nums">{formatINR(openRecTotal)}</div>
          </div>
          <div className="surface-card rounded-2xl p-4">
            <span className="text-[11px] uppercase tracking-wider text-zinc-500">Upcoming Payables</span>
            <div className="mt-1 text-2xl font-bold text-zinc-200 tabular-nums">{formatINR(openPayTotal)}</div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-950 p-0.5 text-xs">
            {(["all", "overdue", "open", "paid"] as const).map((tab) => (
              <button
                key={tab}
                onClick={() => setFilter(tab)}
                className={`rounded-md px-3 py-1.5 font-medium capitalize ${
                  filter === tab ? "bg-zinc-100 text-zinc-950" : "text-zinc-400 hover:text-white"
                }`}
              >
                {tab}
              </button>
            ))}
          </div>
          {statusMsg && <p className="text-xs font-medium text-zinc-200">{statusMsg}</p>}
        </div>

        <div className="surface-card overflow-x-auto rounded-2xl">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-zinc-800 bg-zinc-950/60 text-zinc-400">
              <tr>
                <th className="px-4 py-3.5 font-medium">Invoice #</th>
                <th className="px-4 py-3.5 font-medium">Direction</th>
                <th className="px-4 py-3.5 font-medium">Counterparty</th>
                <th className="px-4 py-3.5 font-medium">Due Date</th>
                <th className="px-4 py-3.5 font-medium">Amount</th>
                <th className="px-4 py-3.5 font-medium">Outstanding</th>
                <th className="px-4 py-3.5 font-medium">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-800/70">
              {visible.map((inv) => (
                <tr key={inv.id} className="transition hover:bg-zinc-900/50">
                  <td className="px-4 py-3.5 font-semibold text-white">{inv.invoice_number}</td>
                  <td className="px-4 py-3.5 capitalize text-zinc-300">{inv.direction}</td>
                  <td className="px-4 py-3.5 text-zinc-200">{inv.counterparty_name}</td>
                  <td className="px-4 py-3.5 text-zinc-400 tabular-nums">{inv.due_date}</td>
                  <td className="px-4 py-3.5 text-zinc-300 tabular-nums">{formatINR(inv.amount_inr)}</td>
                  <td className="px-4 py-3.5 font-semibold text-white tabular-nums">
                    {formatINR(inv.outstanding_inr)}
                  </td>
                  <td className="px-4 py-3.5">
                    <span
                      className={`rounded-md border px-2 py-0.5 text-[10px] font-bold uppercase ${
                        inv.status === "overdue"
                          ? "border-rose-500/40 bg-rose-500/10 text-rose-300"
                          : inv.status === "paid"
                          ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                          : "border-amber-500/40 bg-amber-500/10 text-amber-300"
                      }`}
                    >
                      {inv.status}
                    </span>
                  </td>
                </tr>
              ))}
              {visible.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-zinc-500">
                    No matching invoices. Upload an invoices CSV or load the Service MSME sample.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </main>
    </div>
  );
}
