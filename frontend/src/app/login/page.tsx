"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, setActiveBusinessId, setToken } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  // Subtle GPU-accelerated 3D tilt + specular sheen state
  const [tilt, setTilt] = useState({ rx: 0, ry: 0, gx: 50, gy: 50, active: false });

  function handlePointerMove(e: React.PointerEvent<HTMLDivElement>) {
    if (e.pointerType !== "mouse") return;
    const rect = e.currentTarget.getBoundingClientRect();
    const px = (e.clientX - rect.left) / rect.width;
    const py = (e.clientY - rect.top) / rect.height;
    setTilt({
      rx: (0.5 - py) * 7,
      ry: (px - 0.5) * 8,
      gx: px * 100,
      gy: py * 100,
      active: true,
    });
  }

  function handlePointerLeave() {
    setTilt({ rx: 0, ry: 0, gx: 50, gy: 50, active: false });
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res =
        mode === "login"
          ? await api.login({ email: email.trim(), password })
          : await api.register({ email: email.trim(), password, full_name: fullName.trim() });
      setToken(res.access_token);
      const businesses = await api.listBusinesses();
      if (businesses.length > 0) {
        setActiveBusinessId(businesses[0].id);
        router.push("/dashboard");
      } else {
        if (typeof window !== "undefined") localStorage.removeItem("fos_biz_id");
        router.push("/onboarding");
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main
      className="relative flex min-h-screen items-center justify-center overflow-hidden bg-[#02050b] px-4 py-10"
      style={{ perspective: "1400px" }}
    >
      {/* Ambient ice-blue / slate glow */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -left-24 bottom-0 h-[420px] w-[520px] rounded-full bg-sky-500/12 blur-[120px] transition-transform duration-500 ease-out"
        style={{ transform: `translate3d(${tilt.ry * -2.5}px, ${tilt.rx * 2.5}px, 0)` }}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-24 top-0 h-[420px] w-[520px] rounded-full bg-sky-400/12 blur-[130px] transition-transform duration-500 ease-out"
        style={{ transform: `translate3d(${tilt.ry * 2.5}px, ${tilt.rx * -2.5}px, 0)` }}
      />

      {/* Neural-mesh constellation backdrop with subtle 3D parallax */}
      <svg
        aria-hidden="true"
        viewBox="0 0 1200 800"
        className="pointer-events-none absolute inset-0 h-full w-full opacity-55 transition-transform duration-300 ease-out"
        style={{ transform: `translate3d(${tilt.ry * -1.4}px, ${tilt.rx * 1.4}px, 0) scale(1.02)` }}
        preserveAspectRatio="xMidYMid slice"
      >
        <g stroke="rgba(186,214,247,0.22)" strokeWidth="0.9" fill="none">
          <path d="M760 20 L890 110 L1030 45 L1160 120 M890 110 L960 230 L1110 190 L1185 280 M960 230 L840 280 L920 390 L1080 360 L1170 460 M1030 45 L1110 190 M890 110 L810 185 L840 280 M1080 360 L1185 280 M920 390 L1040 490 L1170 460" />
          <path d="M15 470 L130 560 L250 495 L320 610 M130 560 L85 695 L220 740 L340 690 M85 695 L25 780 M130 560 L220 740 M250 495 L195 620 L320 610" />
        </g>
        <g fill="rgba(219,234,254,0.6)">
          <circle cx="760" cy="20" r="2" />
          <circle cx="890" cy="110" r="2.8" />
          <circle cx="1030" cy="45" r="2.2" />
          <circle cx="1160" cy="120" r="2" />
          <circle cx="960" cy="230" r="2.6" />
          <circle cx="1110" cy="190" r="2.4" />
          <circle cx="1185" cy="280" r="2" />
          <circle cx="840" cy="280" r="2" />
          <circle cx="920" cy="390" r="2.4" />
          <circle cx="1080" cy="360" r="2.2" />
          <circle cx="1170" cy="460" r="2" />
          <circle cx="130" cy="560" r="2.8" />
          <circle cx="250" cy="495" r="2.2" />
          <circle cx="85" cy="695" r="2.4" />
          <circle cx="220" cy="740" r="2.4" />
          <circle cx="320" cy="610" r="2" />
        </g>
      </svg>

      {/* Main 3D Frosted Glass Card */}
      <div
        onPointerMove={handlePointerMove}
        onPointerLeave={handlePointerLeave}
        style={{
          transform: `rotateX(${tilt.rx}deg) rotateY(${tilt.ry}deg)`,
          transformStyle: "preserve-3d",
        }}
        className="relative z-10 grid w-full max-w-[820px] overflow-hidden rounded-[28px] border border-white/20 bg-gradient-to-br from-[#16202e]/65 via-[#0b1019]/75 to-[#06090f]/85 shadow-[0_30px_90px_-20px_rgba(0,0,0,0.9),inset_0_1px_0_rgba(255,255,255,0.2)] backdrop-blur-2xl transition-transform duration-200 ease-out md:grid-cols-12"
      >
        {/* Dynamic interactive specular glass reflection */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 transition-opacity duration-300"
          style={{
            opacity: tilt.active ? 1 : 0.35,
            background: `radial-gradient(560px circle at ${tilt.gx}% ${tilt.gy}%, rgba(226, 232, 240, 0.11), transparent 45%)`,
          }}
        />

        {/* Left Brand Column (1:1 3D Metallic F Squircle + Founder OS) */}
        <section
          className="relative flex flex-col items-center justify-center px-8 py-12 md:col-span-5 md:py-16"
          style={{ transform: "translateZ(36px)" }}
        >
          <div
            className="group relative flex h-32 w-32 items-center justify-center rounded-[28px] border border-white/50 shadow-[0_24px_60px_rgba(0,0,0,0.9),0_0_32px_rgba(186,214,247,0.24),inset_0_1px_2px_rgba(255,255,255,0.65)] transition-transform duration-300 ease-out hover:scale-105"
            style={{
              transform: `translate3d(${tilt.ry * 0.9}px, ${tilt.rx * -0.9}px, 24px)`,
              background:
                "conic-gradient(from 215deg at 50% 50%, #090b0f 0deg, #64748b 50deg, #e2e8f0 105deg, #0f172a 170deg, #07090d 230deg, #94a3b8 300deg, #090b0f 360deg)",
            }}
          >
            <div className="pointer-events-none absolute inset-[2px] rounded-[26px] bg-gradient-to-b from-white/25 via-transparent to-black/55" />
            <svg
              aria-hidden="true"
              viewBox="0 0 64 64"
              className="relative h-16 w-16 drop-shadow-[0_6px_12px_rgba(0,0,0,0.88)] transition-transform duration-300 group-hover:scale-105"
            >
              <defs>
                <linearGradient id="fFill" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#334155" />
                  <stop offset="50%" stopColor="#0f172a" />
                  <stop offset="100%" stopColor="#020617" />
                </linearGradient>
                <linearGradient id="fStroke" x1="0" y1="0" x2="1" y2="1">
                  <stop offset="0%" stopColor="#f8fafc" stopOpacity="0.95" />
                  <stop offset="50%" stopColor="#94a3b8" stopOpacity="0.65" />
                  <stop offset="100%" stopColor="#e2e8f0" stopOpacity="0.85" />
                </linearGradient>
              </defs>
              <path
                d="M18 10 H48 V20 H29 V28 H44 V38 H29 V54 H18 Z"
                fill="url(#fFill)"
                stroke="url(#fStroke)"
                strokeWidth="1.6"
                strokeLinejoin="round"
              />
            </svg>
          </div>

          <h1 className="mt-5 text-3xl font-normal tracking-tight text-zinc-100 drop-shadow-[0_2px_10px_rgba(0,0,0,0.8)]">
            Founder OS
          </h1>
        </section>

        {/* Subtle Vertical Hairline Divider */}
        <div
          aria-hidden="true"
          className="hidden md:col-span-1 md:flex md:items-center md:justify-center"
        >
          <div className="h-[76%] w-px bg-gradient-to-b from-transparent via-white/25 to-transparent" />
        </div>

        {/* Right Auth Column */}
        <section
          className="relative flex flex-col justify-center px-8 pb-12 pt-4 md:col-span-6 md:pl-2 md:pr-12 md:py-12"
          style={{ transform: "translateZ(20px)" }}
        >
          <div
            role="tablist"
            aria-label="Authentication mode"
            className="mb-7 grid grid-cols-2 gap-3"
          >
            <button
              type="button"
              role="tab"
              aria-selected={mode === "login"}
              onClick={() => {
                setMode("login");
                setError("");
              }}
              className={`rounded-xl border py-2 text-sm font-medium transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 active:scale-[0.98] ${
                mode === "login"
                  ? "border-white/55 bg-white/[0.08] text-white shadow-[0_0_18px_rgba(255,255,255,0.1)]"
                  : "border-white/15 bg-white/[0.02] text-zinc-400 hover:border-white/30 hover:text-zinc-200"
              }`}
            >
              Sign in
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "register"}
              onClick={() => {
                setMode("register");
                setError("");
              }}
              className={`rounded-xl border py-2 text-sm font-medium transition-all duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 active:scale-[0.98] ${
                mode === "register"
                  ? "border-white/55 bg-white/[0.08] text-white shadow-[0_0_18px_rgba(255,255,255,0.1)]"
                  : "border-white/15 bg-white/[0.02] text-zinc-400 hover:border-white/30 hover:text-zinc-200"
              }`}
            >
              Create account
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "register" && (
              <div>
                <label htmlFor="fullName" className="block text-xs font-medium text-zinc-300">
                  Full Name
                </label>
                <input
                  id="fullName"
                  required
                  autoComplete="name"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Enter your full name"
                  className="mt-1.5 w-full rounded-xl border border-white/15 bg-white/[0.07] px-4 py-2.5 text-sm text-white placeholder-zinc-400 transition focus:border-white/45 focus:bg-white/[0.1] focus:outline-none"
                />
              </div>
            )}

            <div>
              <label htmlFor="email" className="block text-xs font-medium text-zinc-300">
                Email Address or Phone Number
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Enter email or phone"
                className="mt-1.5 w-full rounded-xl border border-white/15 bg-white/[0.07] px-4 py-2.5 text-sm text-white placeholder-zinc-400 transition focus:border-white/45 focus:bg-white/[0.1] focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="password" className="block text-xs font-medium text-zinc-300">
                Password
              </label>
              <div className="relative mt-1.5">
                <input
                  id="password"
                  type={showPassword ? "text" : "password"}
                  required
                  minLength={8}
                  autoComplete={mode === "login" ? "current-password" : "new-password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full rounded-xl border border-white/15 bg-white/[0.07] px-4 py-2.5 pr-14 text-sm text-white placeholder-zinc-400 transition focus:border-white/45 focus:bg-white/[0.1] focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] font-medium text-zinc-400 hover:text-white"
                >
                  {showPassword ? "Hide" : "Show"}
                </button>
              </div>
            </div>

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-xs text-rose-200"
              >
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="mt-2 w-full rounded-xl border border-white/35 bg-white/[0.06] py-2.5 text-sm font-medium text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.14)] transition-all duration-200 hover:border-white/60 hover:bg-white/[0.12] hover:shadow-[0_0_24px_rgba(255,255,255,0.12)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white/40 active:scale-[0.99] disabled:opacity-50"
            >
              {loading
                ? "Authenticating..."
                : mode === "login"
                ? "Sign in to Cockpit"
                : "Create account"}
            </button>
          </form>
        </section>
      </div>
    </main>
  );
}
