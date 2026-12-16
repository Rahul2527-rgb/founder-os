"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { api, clearAuth } from "@/lib/api";
import { NotificationBar } from "@/components/NotificationBar";

const LINKS = [
  { href: "/dashboard", label: "Dashboard" },
  { href: "/receivables", label: "Receivables" },
  { href: "/referral", label: "Credit Referral" },
  { href: "/privacy", label: "DPDP Privacy" },
  { href: "/onboarding", label: "Data Setup" },
  { href: "/releases", label: "Releases" },
];

export function NavShell({ businessName }: { businessName?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [appVersion, setAppVersion] = useState<string>("v1.1.0");

  useEffect(() => {
    api
      .getLatestRelease()
      .then((r) => setAppVersion(r.version))
      .catch(() => {});
  }, []);

  return (
    <header className="sticky top-0 z-30 border-b border-white/10 bg-[#04060a]/85 backdrop-blur-2xl">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
        <div className="flex items-center gap-5">
          <Link href="/dashboard" className="group flex items-center gap-2.5 font-semibold tracking-tight text-white">
            <span className="metallic-squircle inline-flex h-8 w-8 items-center justify-center rounded-lg text-sm font-black text-zinc-100 transition group-hover:scale-105">
              F
            </span>
            <span className="text-base tracking-tight">FounderOS</span>
          </Link>

          {businessName && (
            <span className="hidden items-center gap-1.5 rounded-full border border-zinc-700/80 bg-zinc-900/90 px-3 py-1 text-xs font-medium text-zinc-200 lg:inline-flex">
              <span className="h-1.5 w-1.5 rounded-full bg-zinc-300" />
              {businessName}
            </span>
          )}

          <nav className="hidden items-center gap-1 md:flex">
            {LINKS.map((l) => {
              const active = pathname === l.href;
              return (
                <Link
                  key={l.href}
                  href={l.href}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "border border-zinc-700 bg-zinc-100 text-zinc-950 shadow-sm"
                      : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-100"
                  }`}
                >
                  {l.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="flex items-center gap-2">
          <Link
            href="/releases"
            className="hidden rounded-full border border-white/15 bg-white/[0.04] px-2.5 py-1 text-[11px] font-semibold text-zinc-300 transition hover:border-white/35 hover:text-white sm:inline-flex"
            title="View monthly updates & release manager"
          >
            {appVersion}
          </Link>
          <button
            onClick={() => setMobileOpen((v) => !v)}
            className="rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs text-zinc-300 md:hidden"
          >
            Menu
          </button>
          <button
            onClick={() => {
              clearAuth();
              router.push("/login");
            }}
            className="rounded-lg border border-zinc-700/80 bg-zinc-900/80 px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-zinc-500 hover:bg-zinc-800"
          >
            Sign out
          </button>
        </div>
      </div>

      {mobileOpen && (
        <nav className="flex flex-wrap gap-1.5 border-t border-zinc-800 px-4 py-3 md:hidden">
          {LINKS.map((l) => {
            const active = pathname === l.href;
            return (
              <Link
                key={l.href}
                href={l.href}
                onClick={() => setMobileOpen(false)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                  active ? "bg-zinc-100 text-zinc-950" : "bg-zinc-900 text-zinc-300"
                }`}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
      )}
      <NotificationBar />
    </header>
  );
}
