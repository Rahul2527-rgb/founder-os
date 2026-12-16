"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { NavShell } from "@/components/NavShell";
import { api, setActiveBusinessId } from "@/lib/api";

const ARCHETYPES = [
  { id: "retail", title: "Retail Shop", sub: "Daily Cash / UPI receipts" },
  { id: "restaurant", title: "Restaurant / Cafe", sub: "High-frequency daily POS" },
  { id: "wholesale", title: "Wholesale Trader", sub: "20–50d invoice cycles" },
  { id: "service", title: "Service Agency", sub: "Lumpy B2B retainer invoices" },
  { id: "manufacturing", title: "Manufacturer", sub: "25–45d receivable lags" },
];

export default function OnboardingPage() {
  const router = useRouter();
  const [name, setName] = useState("Shree Ganesh Mart");
  const [archetype, setArchetype] = useState("retail");
  const [balance, setBalance] = useState("79752");
  const [consentAccepted, setConsentAccepted] = useState(true);
  const [txFile, setTxFile] = useState<File | null>(null);
  const [invFile, setInvFile] = useState<File | null>(null);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);

  async function setupAndLoad(preset?: "retail_daily" | "service_invoiced") {
    if (!consentAccepted) {
      setStatus("Please grant DPDP cash-flow forecasting consent to proceed.");
      return;
    }
    setLoading(true);
    setStatus("Creating business profile and recording DPDP consent...");
    try {
      const chosenName =
        preset === "service_invoiced" && name === "Shree Ganesh Mart"
          ? "Apex Digital Services"
          : name;
      const biz = await api.createBusiness({
        name: chosenName,
        archetype: preset === "service_invoiced" ? "service" : preset === "retail_daily" ? "retail" : archetype,
        opening_balance_inr: Number(balance) || 0,
        inflow_haircut: 0.1,
      });
      setActiveBusinessId(biz.id);
      await api.grantConsent(biz.id, {
        source_type: preset ? "sample" : "csv_upload",
        purpose: "cashflow_forecasting",
      });

      if (preset) {
        setStatus(`Seeding ${preset} ledger and running Prophet forecast...`);
        await api.ingestSample(biz.id, preset);
      } else {
        if (txFile) {
          setStatus("Uploading bank/cash transactions CSV...");
          await api.uploadCsv(biz.id, "transactions", txFile);
        }
        if (invFile) {
          setStatus("Uploading receivables/payables CSV...");
          await api.uploadCsv(biz.id, "invoices", invFile);
        }
      }
      router.push("/dashboard");
    } catch (err: unknown) {
      setStatus(err instanceof Error ? err.message : "Onboarding failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen pb-16">
      <NavShell />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
        <div className="mb-6">
          <span className="rounded-full border border-zinc-700 bg-zinc-900 px-3 py-1 text-[11px] font-medium text-zinc-300">
            Guided Setup • DPDP Compliant
          </span>
          <h1 className="mt-3 text-2xl font-bold text-white">Connect Your MSME Ledger</h1>
          <p className="mt-1 text-xs text-zinc-400">
            Configure your opening cash position, choose your revenue rhythm, and load CSV statements or a sample
            Indian MSME dataset.
          </p>
        </div>

        <div className="surface-card space-y-6 rounded-2xl p-6">
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                Business Name
              </label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3.5 py-2.5 text-sm text-white focus:border-zinc-300 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium uppercase tracking-wider text-zinc-400">
                Current Cash / Bank Balance (₹)
              </label>
              <input
                type="number"
                value={balance}
                onChange={(e) => setBalance(e.target.value)}
                className="mt-1.5 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3.5 py-2.5 text-sm text-white tabular-nums focus:border-zinc-300 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-medium uppercase tracking-wider text-zinc-400">
              Select Business Archetype
            </label>
            <div className="mt-2 grid gap-2.5 sm:grid-cols-5">
              {ARCHETYPES.map((a) => {
                const selected = archetype === a.id;
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => setArchetype(a.id)}
                    className={`rounded-xl border p-3 text-left transition ${
                      selected
                        ? "border-zinc-200 bg-zinc-100 text-zinc-950"
                        : "border-zinc-800 bg-zinc-900/60 text-zinc-300 hover:border-zinc-600"
                    }`}
                  >
                    <div className="text-xs font-bold">{a.title}</div>
                    <div className={`mt-1 text-[10px] ${selected ? "text-zinc-700" : "text-zinc-500"}`}>
                      {a.sub}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="rounded-xl border border-zinc-700/80 bg-zinc-900/70 p-4">
            <label className="flex items-start gap-3 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={consentAccepted}
                onChange={(e) => setConsentAccepted(e.target.checked)}
                className="mt-0.5 accent-zinc-100"
              />
              <span>
                <strong className="text-white">DPDP Consent (Purpose-Bound):</strong> I authorize FounderOS to process
                my uploaded ledger solely for 56-day cash-flow forecasting and Business Health Scoring. I can revoke or
                erase all financial data anytime in DPDP Privacy.
              </span>
            </label>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-zinc-800 bg-zinc-950/80 p-5">
              <p className="text-xs font-bold uppercase tracking-wider text-white">Option A • Upload CSV Ledgers</p>
              <label className="mt-3 block text-[11px] text-zinc-400">
                Transactions CSV (`date, direction, amount_inr`)
              </label>
              <input
                type="file"
                accept=".csv"
                onChange={(e) => setTxFile(e.target.files?.[0] || null)}
                className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 p-2 text-xs text-zinc-300"
              />
              <label className="mt-3 block text-[11px] text-zinc-400">
                Invoices CSV (optional, for B2B receivables)
              </label>
              <input
                type="file"
                accept=".csv"
                onChange={(e) => setInvFile(e.target.files?.[0] || null)}
                className="mt-1.5 w-full rounded-lg border border-zinc-800 bg-zinc-900 p-2 text-xs text-zinc-300"
              />
              <button
                disabled={loading}
                onClick={() => setupAndLoad()}
                className="mt-4 w-full rounded-lg border border-zinc-600 bg-zinc-900 py-2.5 text-xs font-semibold text-white transition hover:bg-zinc-800 disabled:opacity-50"
              >
                Create Profile &amp; Run Forecast
              </button>
            </div>

            <div className="rounded-xl border border-zinc-700/80 bg-gradient-to-b from-zinc-900 to-zinc-950 p-5">
              <p className="text-xs font-bold uppercase tracking-wider text-white">
                Option B • 1-Click Sample Indian MSME
              </p>
              <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
                Seed 220 days of Review III-calibrated data and inspect live forecasts immediately.
              </p>
              <div className="mt-5 space-y-2.5">
                <button
                  disabled={loading}
                  onClick={() => setupAndLoad("retail_daily")}
                  className="w-full rounded-lg bg-zinc-100 py-2.5 text-xs font-bold text-zinc-950 transition hover:bg-white disabled:opacity-50"
                >
                  Load Daily-Cash Retail MSME
                </button>
                <button
                  disabled={loading}
                  onClick={() => setupAndLoad("service_invoiced")}
                  className="w-full rounded-lg border border-zinc-600 bg-zinc-900 py-2.5 text-xs font-semibold text-zinc-100 transition hover:border-zinc-400 hover:bg-zinc-800 disabled:opacity-50"
                >
                  Load Invoice-Driven Service MSME
                </button>
              </div>
            </div>
          </div>

          {status && (
            <div className="rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2.5 text-xs font-medium text-zinc-200">
              {status}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
