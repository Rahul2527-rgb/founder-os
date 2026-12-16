"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { NavShell } from "@/components/NavShell";
import { api, getToken } from "@/lib/api";

type ReleaseItem = Awaited<ReturnType<typeof api.listReleases>>[number];

const DEFAULT_FLAGS: Record<string, boolean> = {
  bilingual_voice: true,
  daily_whatsapp_reports: true,
  credit_referral_gate: true,
  predictive_haircut_radar: true,
};

export default function ReleasesPage() {
  const router = useRouter();
  const [releases, setReleases] = useState<ReleaseItem[]>([]);
  const [latest, setLatest] = useState<ReleaseItem | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [version, setVersion] = useState("v1.2.0");
  const [title, setTitle] = useState("");
  const [releaseType, setReleaseType] = useState<"monthly" | "market_update" | "hotfix">("monthly");
  const [status, setStatus] = useState<"published" | "staged">("published");
  const [changelog, setChangelog] = useState("");
  const [flags, setFlags] = useState<Record<string, boolean>>(DEFAULT_FLAGS);

  async function loadAll() {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    try {
      const [lat, list] = await Promise.all([api.getLatestRelease(), api.listReleases()]);
      setLatest(lat);
      setReleases(list);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load releases");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadAll();
  }, []);

  async function handlePublish(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setNotice("");
    setSaving(true);
    try {
      await api.createRelease({
        version: version.trim(),
        title: title.trim(),
        release_type: releaseType,
        status,
        changelog: changelog.trim(),
        feature_flags: flags,
      });
      setTitle("");
      setChangelog("");
      setNotice(`Release ${version.trim()} (${status}) saved successfully.`);
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to save release");
    } finally {
      setSaving(false);
    }
  }

  async function handlePromote(id: string, nextStatus: "published" | "archived") {
    setError("");
    setNotice("");
    try {
      await api.updateRelease(id, { status: nextStatus });
      setNotice(`Release updated to ${nextStatus}.`);
      await loadAll();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update release");
    }
  }

  return (
    <div className="min-h-screen pb-16">
      <NavShell />
      <main className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-6">
        <div className="surface-card flex flex-wrap items-center justify-between gap-4 rounded-2xl p-6">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-widest text-zinc-400">
              Admin &amp; Founder Release Console
            </p>
            <h1 className="mt-1 text-2xl font-bold tracking-tight text-white">
              Monthly Updates &amp; Version Management
            </h1>
            <p className="mt-1 text-xs text-zinc-400">
              Maintainable Play Store–style monthly releases, market updates, and live feature flags.
            </p>
          </div>
          {latest && (
            <div className="rounded-2xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-right">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                Active Live Version
              </p>
              <p className="mt-0.5 text-xl font-bold text-white">{latest.version}</p>
              <p className="text-[11px] text-zinc-300">{latest.title}</p>
            </div>
          )}
        </div>

        <div className="grid gap-6 lg:grid-cols-12">
          {/* Publish New Monthly / Market Update */}
          <section className="surface-card rounded-2xl p-5 lg:col-span-5">
            <h2 className="text-base font-bold text-white">Publish New Software Update</h2>
            <p className="mt-1 text-xs text-zinc-400">
              Roll out a monthly release, market update, or hotfix to customers.
            </p>

            <form onSubmit={handlePublish} className="mt-4 space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-medium text-zinc-300">Version</label>
                  <input
                    required
                    value={version}
                    onChange={(e) => setVersion(e.target.value)}
                    placeholder="v1.2.0"
                    className="mt-1 w-full rounded-xl border border-white/15 bg-white/[0.05] px-3 py-2 text-xs text-white focus:border-white/40 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-zinc-300">Update Type</label>
                  <select
                    value={releaseType}
                    onChange={(e) => setReleaseType(e.target.value as "monthly" | "market_update" | "hotfix")}
                    className="mt-1 w-full rounded-xl border border-white/15 bg-zinc-950 px-3 py-2 text-xs text-white focus:border-white/40 focus:outline-none"
                  >
                    <option value="monthly">Monthly Update</option>
                    <option value="market_update">Market Update</option>
                    <option value="hotfix">Hotfix</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-300">Release Title</label>
                <input
                  required
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g., December GST & Receivables Automation"
                  className="mt-1 w-full rounded-xl border border-white/15 bg-white/[0.05] px-3 py-2 text-xs text-white focus:border-white/40 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-300">Release Notes / Changelog</label>
                <textarea
                  required
                  rows={4}
                  value={changelog}
                  onChange={(e) => setChangelog(e.target.value)}
                  placeholder="• What improved for MSME founders..."
                  className="mt-1 w-full rounded-xl border border-white/15 bg-white/[0.05] px-3 py-2 text-xs text-white focus:border-white/40 focus:outline-none"
                />
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-300">Rollout Mode</label>
                <div className="mt-1 grid grid-cols-2 gap-2 text-xs">
                  {(["published", "staged"] as const).map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => setStatus(s)}
                      className={`rounded-xl border py-2 font-medium capitalize transition ${
                        status === s
                          ? "border-white/50 bg-white text-zinc-950"
                          : "border-white/15 bg-white/[0.03] text-zinc-300"
                      }`}
                    >
                      {s === "published" ? "Publish Now" : "Stage Draft"}
                    </button>
                  ))}
                </div>
              </div>

              <div className="space-y-2 border-t border-white/10 pt-3">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                  Module Feature Flags
                </p>
                {Object.entries(flags).map(([key, val]) => (
                  <label key={key} className="flex items-center justify-between text-xs text-zinc-200">
                    <span className="font-mono text-[11px]">{key}</span>
                    <input
                      type="checkbox"
                      checked={val}
                      onChange={(e) => setFlags((prev) => ({ ...prev, [key]: e.target.checked }))}
                      className="rounded border-zinc-600 bg-zinc-950"
                    />
                  </label>
                ))}
              </div>

              {error && (
                <p className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                  {error}
                </p>
              )}
              {notice && (
                <p className="rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
                  {notice}
                </p>
              )}

              <button
                type="submit"
                disabled={saving}
                className="w-full rounded-xl bg-zinc-100 py-2.5 text-xs font-bold text-zinc-950 transition hover:bg-white disabled:opacity-50"
              >
                {saving ? "Publishing..." : status === "published" ? "Publish Update" : "Save Staged Draft"}
              </button>
            </form>
          </section>

          {/* Release History */}
          <section className="surface-card space-y-4 rounded-2xl p-5 lg:col-span-7">
            <h2 className="text-base font-bold text-white">Release History</h2>
            {loading ? (
              <p className="text-xs text-zinc-400">Loading releases...</p>
            ) : (
              <div className="space-y-3">
                {releases.map((rel) => (
                  <div
                    key={rel.id}
                    className={`rounded-xl border p-4 ${
                      rel.status === "published"
                        ? "border-emerald-500/40 bg-emerald-500/5"
                        : "border-white/10 bg-white/[0.03]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-md bg-zinc-100 px-2 py-0.5 text-xs font-bold text-zinc-950">
                          {rel.version}
                        </span>
                        <span className="rounded-md border border-white/15 bg-black/40 px-2 py-0.5 text-[10px] uppercase text-zinc-300">
                          {rel.release_type.replace("_", " ")}
                        </span>
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            rel.status === "published"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : rel.status === "staged"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-zinc-800 text-zinc-400"
                          }`}
                        >
                          {rel.status}
                        </span>
                      </div>
                      <span className="text-[11px] text-zinc-500">
                        {new Date(rel.published_at).toLocaleDateString("en-IN")} • {rel.created_by}
                      </span>
                    </div>

                    <h3 className="mt-2 text-sm font-semibold text-white">{rel.title}</h3>
                    <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-zinc-300">
                      {rel.changelog}
                    </p>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-white/10 pt-2.5">
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(rel.feature_flags).map(([k, v]) => (
                          <span
                            key={k}
                            className={`rounded px-2 py-0.5 text-[10px] font-mono ${
                              v ? "bg-white/10 text-zinc-200" : "bg-zinc-900 text-zinc-500 line-through"
                            }`}
                          >
                            {k}
                          </span>
                        ))}
                      </div>
                      {rel.status !== "published" && (
                        <button
                          type="button"
                          onClick={() => void handlePromote(rel.id, "published")}
                          className="rounded-lg bg-zinc-100 px-3 py-1 text-[11px] font-bold text-zinc-950 hover:bg-white"
                        >
                          Promote to Live
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
