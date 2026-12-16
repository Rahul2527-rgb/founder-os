"use client";

import { useEffect, useState } from "react";
import { NavShell } from "@/components/NavShell";
import { api, ConsentRecord, getActiveBusinessId } from "@/lib/api";

export default function PrivacyPage() {
  const bizId = getActiveBusinessId();
  const [consents, setConsents] = useState<ConsentRecord[]>([]);
  const [receipt, setReceipt] = useState("");
  const [confirmOpen, setConfirmOpen] = useState(false);

  async function refresh() {
    if (!bizId) return;
    setConsents(await api.listConsents(bizId));
  }

  useEffect(() => {
    refresh();
  }, [bizId]);

  async function revoke(cid: string) {
    if (!bizId) return;
    await api.revokeConsent(bizId, cid);
    await refresh();
  }

  async function eraseAll() {
    if (!bizId) return;
    const res = await api.eraseData(bizId);
    setConfirmOpen(false);
    setReceipt(`DPDP hard-erasure complete. Anonymized statutory receipt ID: ${res.erasure_receipt_id}`);
    await refresh();
  }

  return (
    <div className="min-h-screen pb-16">
      <NavShell />
      <main className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">DPDP Consent Ledger &amp; Data Erasure</h1>
            <p className="mt-1 text-xs text-zinc-400">
              Manage purpose-bound consent records or exercise your Right to Erasure under DPDP Rules 2025.
            </p>
          </div>
          <button
            onClick={() => setConfirmOpen(true)}
            className="rounded-lg border border-rose-500/50 bg-rose-500/15 px-4 py-2 text-xs font-bold text-rose-300 transition hover:bg-rose-500/25"
          >
            Delete All Financial Data
          </button>
        </div>

        {receipt && (
          <div className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 p-3.5 text-xs text-emerald-300">
            {receipt}
          </div>
        )}

        <div className="space-y-3">
          {consents.map((c) => (
            <div
              key={c.id}
              className="surface-card flex flex-wrap items-center justify-between gap-3 rounded-2xl p-4"
            >
              <div className="text-xs">
                <p className="font-semibold text-white">
                  Purpose: {c.purpose} • Source: {c.source_type}
                </p>
                <p className="mt-1 text-zinc-400">
                  Granted: {new Date(c.granted_at).toLocaleString()} • Expires:{" "}
                  {new Date(c.expires_at).toLocaleDateString()}
                </p>
              </div>
              <div className="flex items-center gap-3">
                <span
                  className={`rounded-md border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                    c.status === "active"
                      ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                      : "border-zinc-700 bg-zinc-900 text-zinc-400"
                  }`}
                >
                  {c.status}
                </span>
                {c.status === "active" && (
                  <button
                    onClick={() => revoke(c.id)}
                    className="rounded-lg border border-rose-500/40 px-3 py-1 text-xs font-semibold text-rose-300 transition hover:bg-rose-500/10"
                  >
                    Revoke
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>

        {confirmOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
            <div className="surface-card w-full max-w-md rounded-2xl p-6">
              <h3 className="text-base font-bold text-white">Confirm DPDP Right to Erasure</h3>
              <p className="mt-2 text-xs leading-relaxed text-zinc-400">
                This permanently hard-deletes all uploaded transactions, invoices, forecasts, health scores, actions,
                and chat logs while retaining only an anonymized statutory compliance receipt.
              </p>
              <div className="mt-5 flex justify-end gap-2">
                <button
                  onClick={() => setConfirmOpen(false)}
                  className="rounded-lg border border-zinc-700 px-4 py-2 text-xs font-medium text-zinc-300 hover:bg-zinc-800"
                >
                  Cancel
                </button>
                <button
                  onClick={eraseAll}
                  className="rounded-lg bg-rose-600 px-4 py-2 text-xs font-bold text-white hover:bg-rose-500"
                >
                  Permanently Erase Data
                </button>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
