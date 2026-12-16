"use client";

import { useEffect, useState } from "react";
import { NavShell } from "@/components/NavShell";
import { api, formatINR, getActiveBusinessId, LendingOffer } from "@/lib/api";

export default function ReferralPage() {
  const bizId = getActiveBusinessId();
  const [elig, setElig] = useState<{
    eligible: boolean;
    health_score: number;
    health_band: string;
    shortfall_predicted: boolean;
    data_coverage_days: number;
    reasons: string[];
  } | null>(null);
  const [offers, setOffers] = useState<LendingOffer[]>([]);
  const [lspNotice, setLspNotice] = useState("");
  const [selectedKfs, setSelectedKfs] = useState<LendingOffer | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    if (!bizId) return;
    api.referralEligibility(bizId).then(setElig).catch((e) => setErr(e.message));
  }, [bizId]);

  async function requestOffers() {
    if (!bizId || !confirmed) return;
    setErr("");
    try {
      const consent = await api.grantConsent(bizId, {
        source_type: "partner_fiu_aa",
        purpose: "lending_referral",
      });
      const res = await api.referralOptIn(bizId, consent.id);
      setLspNotice(res.lsp_notice);
      setOffers(res.offers);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to fetch offers");
    }
  }

  return (
    <div className="min-h-screen pb-16">
      <NavShell />
      <main className="mx-auto max-w-4xl space-y-6 px-4 py-6 sm:px-6">
        <div>
          <h1 className="text-2xl font-bold text-white">Opt-In Working-Capital Referral</h1>
          <p className="mt-1 text-xs text-zinc-400">
            RBI Digital Lending Directions (2025) compliant LSP flow: zero borrower fee, neutral APR ranking, Key
            Facts Statement before any decision.
          </p>
        </div>

        {elig && (
          <div className="surface-card rounded-2xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-semibold text-white">
                Eligibility Gate • Score {Math.round(elig.health_score)} / Band {elig.health_band}
              </span>
              <span
                className={`rounded-full border px-3 py-1 text-[11px] font-bold uppercase ${
                  elig.eligible
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                    : "border-amber-500/40 bg-amber-500/10 text-amber-300"
                }`}
              >
                {elig.eligible ? "Eligible" : "Not Yet Eligible"}
              </span>
            </div>
            <ul className="mt-3 list-disc space-y-1 pl-5 text-xs text-zinc-300">
              {elig.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>

            {elig.eligible && offers.length === 0 && (
              <div className="mt-5 space-y-3 border-t border-zinc-800 pt-4">
                <label className="flex items-start gap-2.5 text-xs text-zinc-300">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                    className="mt-0.5 accent-zinc-100"
                  />
                  <span>
                    I explicitly consent to sharing my verified cash-flow summary with regulated lending partners to
                    compare neutral credit offers.
                  </span>
                </label>
                <button
                  disabled={!confirmed}
                  onClick={requestOffers}
                  className="rounded-lg bg-zinc-100 px-4 py-2 text-xs font-bold text-zinc-950 transition hover:bg-white disabled:opacity-40"
                >
                  View Neutral Lender Offers
                </button>
              </div>
            )}
          </div>
        )}

        {err && <p className="text-xs text-rose-400">{err}</p>}
        {lspNotice && (
          <p className="rounded-xl border border-zinc-700 bg-zinc-900/80 p-3.5 text-xs text-zinc-300">{lspNotice}</p>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          {offers.map((o) => (
            <div key={o.id} className="surface-card rounded-2xl p-5">
              <div className="flex items-center justify-between">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                  Rank #{o.display_rank} • Sorted by APR
                </span>
                <span className="rounded-md border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 text-xs font-bold text-emerald-300">
                  APR {o.apr_pct}%
                </span>
              </div>
              <h3 className="mt-2.5 text-base font-bold text-white">{o.lender_name}</h3>
              <p className="text-xs text-zinc-400">{o.product_name}</p>
              <div className="mt-4 space-y-1.5 border-t border-zinc-800 pt-3 text-xs text-zinc-300">
                <div>
                  Sanction Limit: <strong className="text-white tabular-nums">{formatINR(o.sanction_amount_inr)}</strong>
                </div>
                <div>
                  Tenure: {o.tenure_days} days • Interest: {o.annual_interest_rate_pct}% p.a.
                </div>
                <div>
                  Processing Fee: {formatINR(o.processing_fee_inr)} • Cooling-off: {o.cooling_off_days} days
                </div>
              </div>
              <button
                onClick={() => setSelectedKfs(o)}
                className="mt-4 w-full rounded-lg border border-zinc-600 bg-zinc-900 py-2 text-xs font-semibold text-white transition hover:bg-zinc-800"
              >
                Inspect Key Facts Statement (KFS)
              </button>
            </div>
          ))}
        </div>

        {selectedKfs && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
            <div className="surface-card w-full max-w-lg rounded-2xl p-6">
              <h3 className="text-base font-bold text-white">Key Facts Statement — {selectedKfs.lender_name}</h3>
              <div className="mt-4 divide-y divide-zinc-800 rounded-xl border border-zinc-800 bg-zinc-950/70 text-xs">
                {Object.entries(selectedKfs.kfs_payload).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-4 px-3.5 py-2.5">
                    <span className="capitalize text-zinc-400">{k.replaceAll("_", " ")}</span>
                    <span className="text-right font-medium text-zinc-100">{String(v)}</span>
                  </div>
                ))}
              </div>
              <button
                onClick={() => setSelectedKfs(null)}
                className="mt-5 w-full rounded-lg bg-zinc-100 py-2 text-xs font-bold text-zinc-950 hover:bg-white"
              >
                Close KFS
              </button>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
