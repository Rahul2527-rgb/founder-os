const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";

export interface Business {
  id: string;
  name: string;
  archetype: "retail" | "restaurant" | "wholesale" | "service" | "manufacturing";
  revenue_mode: "daily_cash" | "invoice_driven" | "hybrid";
  opening_balance_inr: number;
  balance_as_of: string;
  inflow_haircut: number;
  overdraft_limit_inr: number;
}

export interface ForecastDay {
  date: string;
  day_index: number;
  p10_balance_inr: number;
  base_balance_inr: number;
  p90_balance_inr: number;
  forecast_inflow_inr: number;
  forecast_outflow_inr: number;
  receivable_inflow_inr: number;
  payable_outflow_inr: number;
}

export interface ActionItem {
  id: string;
  rank: number;
  urgency: "critical" | "high" | "medium" | "low";
  category: string;
  impact_inr: number;
  target_date: string | null;
  action_title: string;
  why_summary: string;
  grounded_explanation: string;
  explanation_source: string;
  status: "open" | "completed" | "dismissed";
}

export interface DashboardData {
  business: Business;
  as_of_date: string;
  model_tier: string;
  confidence_tier: "low" | "medium" | "high";
  high_confidence_window_days: number;
  data_coverage_days: number;
  haircut_applied: number;
  first_shortfall_day: number | null;
  first_shortfall_date: string | null;
  lowest_balance_inr: number;
  lowest_balance_date: string;
  snaive_risk_flag: boolean | null;
  health_score: number;
  health_band: string;
  health_band_label: string;
  lowest_component: string;
  lowest_component_reason: string;
  components: Record<string, number | null>;
  raw_metrics: Record<string, number | null>;
  is_partial_score: boolean;
  daily_series: ForecastDay[];
  actions: ActionItem[];
  disclaimer: string;
}

export interface ConsentRecord {
  id: string;
  business_id: string;
  source_type: string;
  purpose: string;
  scope_fi_types: string[];
  status: string;
  aa_consent_handle: string | null;
  granted_at: string;
  expires_at: string;
  revoked_at: string | null;
}

export interface InvoiceItem {
  id: string;
  invoice_number: string;
  direction: "receivable" | "payable";
  counterparty_name: string;
  issue_date: string;
  due_date: string;
  amount_inr: number;
  paid_amount_inr: number;
  outstanding_inr: number;
  status: string;
}

export interface LendingOffer {
  id: string;
  lender_name: string;
  product_name: string;
  sanction_amount_inr: number;
  tenure_days: number;
  annual_interest_rate_pct: number;
  apr_pct: number;
  processing_fee_inr: number;
  cooling_off_days: number;
  kfs_payload: Record<string, unknown>;
  kfs_url: string | null;
  display_rank: number;
}

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("fos_token");
}

export function setToken(token: string) {
  localStorage.setItem("fos_token", token);
}

export function clearAuth() {
  localStorage.removeItem("fos_token");
  localStorage.removeItem("fos_biz_id");
}

export function getActiveBusinessId(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("fos_biz_id");
}

export function setActiveBusinessId(id: string) {
  localStorage.setItem("fos_biz_id", id);
}

export function formatINR(val: number): string {
  const abs = Math.abs(Math.round(val));
  const formatted = abs.toLocaleString("en-IN");
  return val < 0 ? `-₹${formatted}` : `₹${formatted}`;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    clearAuth();
    window.location.replace("/login");
    throw new Error("Session expired. Please sign in again.");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "API request failed");
  }
  return res.json();
}

export const api = {
  register: (body: { email: string; password: string; full_name: string }) =>
    apiFetch<{ access_token: string }>("/auth/register", { method: "POST", body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    apiFetch<{ access_token: string }>("/auth/login", { method: "POST", body: JSON.stringify(body) }),
  listBusinesses: () => apiFetch<Business[]>("/businesses"),
  createBusiness: (body: { name: string; archetype: string; opening_balance_inr: number; inflow_haircut: number }) =>
    apiFetch<Business>("/businesses", { method: "POST", body: JSON.stringify(body) }),
  updateBusiness: (bizId: string, body: Partial<Business>) =>
    apiFetch<Business>(`/businesses/${bizId}`, { method: "PATCH", body: JSON.stringify(body) }),
  grantConsent: (bizId: string, body: { source_type: string; purpose: string }) =>
    apiFetch<ConsentRecord>(`/businesses/${bizId}/consent`, { method: "POST", body: JSON.stringify(body) }),
  listConsents: (bizId: string) => apiFetch<ConsentRecord[]>(`/businesses/${bizId}/consent`),
  revokeConsent: (bizId: string, cid: string) =>
    apiFetch<ConsentRecord>(`/businesses/${bizId}/consent/${cid}/revoke`, { method: "POST" }),
  eraseData: (bizId: string) =>
    apiFetch<{ status: string; erasure_receipt_id: string }>(`/businesses/${bizId}/data`, { method: "DELETE" }),
  ingestSample: (bizId: string, preset: "retail_daily" | "service_invoiced") =>
    apiFetch(`/businesses/${bizId}/ingest/sample`, { method: "POST", body: JSON.stringify({ preset }) }),
  uploadCsv: (bizId: string, kind: "transactions" | "invoices", file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return apiFetch(`/businesses/${bizId}/ingest/${kind}`, { method: "POST", body: fd });
  },
  getDashboard: (bizId: string) => apiFetch<DashboardData>(`/businesses/${bizId}/dashboard`),
  updateActionStatus: (bizId: string, actionId: string, status: "open" | "completed" | "dismissed") =>
    apiFetch(`/businesses/${bizId}/actions/${actionId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  listInvoices: (bizId: string) => apiFetch<InvoiceItem[]>(`/businesses/${bizId}/invoices`),
  listChatSessions: (bizId: string, q?: string) =>
    apiFetch<{
      business_id: string;
      total_count: number;
      sessions: Array<{
        id: string;
        title: string;
        purpose: string;
        message_count: number;
        preview: string;
        created_at: string;
        updated_at: string;
      }>;
    }>(`/businesses/${bizId}/chat/sessions${q?.trim() ? `?q=${encodeURIComponent(q.trim())}` : ""}`),
  deleteChatSession: (bizId: string, sessionId: string) =>
    apiFetch<{ status: string; session_id: string }>(`/businesses/${bizId}/chat/sessions/${sessionId}`, {
      method: "DELETE",
    }),
  getChatHistory: (bizId: string, limit = 100, sessionId?: string | null) =>
    apiFetch<{
      business_id: string;
      session_id?: string | null;
      total_count: number;
      messages: Array<{
        id: string;
        session_id?: string | null;
        role: "user" | "assistant";
        content: string;
        citations: string[];
        guardrail_status: string;
        detected_language: string;
        created_at: string;
      }>;
    }>(`/businesses/${bizId}/chat/history?limit=${limit}${sessionId ? `&session_id=${encodeURIComponent(sessionId)}` : ""}`),
  clearChatHistory: (bizId: string) =>
    apiFetch<{ status: string; deleted_count: number }>(`/businesses/${bizId}/chat/history`, {
      method: "DELETE",
    }),
  chat: (
    bizId: string,
    message: string,
    opts?: {
      language?: "auto" | "hi" | "en";
      voice_gender?: "female" | "male";
      include_audio?: boolean;
      session_id?: string | null;
    }
  ) =>
    apiFetch<{
      answer: string;
      transcript?: string | null;
      citations: string[];
      guardrail_status: string;
      source: string;
      detected_language: string;
      audio_base64?: string | null;
      audio_mime?: string | null;
      session_id?: string | null;
      session_title?: string | null;
      session_purpose?: string | null;
    }>(`/businesses/${bizId}/chat`, {
      method: "POST",
      body: JSON.stringify({
        message,
        language: opts?.language ?? "auto",
        voice_gender: opts?.voice_gender ?? "female",
        include_audio: opts?.include_audio ?? false,
        session_id: opts?.session_id ?? null,
      }),
    }),
  chatVoice: (
    bizId: string,
    audioBlob: Blob,
    transcript?: string,
    opts?: {
      language?: "auto" | "hi" | "en";
      voice_gender?: "female" | "male";
      include_audio?: boolean;
      session_id?: string | null;
    }
  ) => {
    const fd = new FormData();
    fd.append("audio", audioBlob, "voice_note.webm");
    if (transcript && transcript.trim()) {
      fd.append("transcript", transcript.trim());
    }
    fd.append("language", opts?.language ?? "auto");
    fd.append("voice_gender", opts?.voice_gender ?? "female");
    fd.append("include_audio", String(opts?.include_audio ?? true));
    if (opts?.session_id) {
      fd.append("session_id", opts.session_id);
    }
    return apiFetch<{
      answer: string;
      transcript?: string | null;
      citations: string[];
      guardrail_status: string;
      source: string;
      detected_language: string;
      audio_base64?: string | null;
      audio_mime?: string | null;
      session_id?: string | null;
      session_title?: string | null;
      session_purpose?: string | null;
    }>(`/businesses/${bizId}/chat/voice`, { method: "POST", body: fd });
  },
  speakChat: async (
    bizId: string,
    text: string,
    opts?: { language?: "auto" | "hi" | "en"; voice_gender?: "female" | "male" }
  ): Promise<Blob> => {
    const token = getToken();
    const headers = new Headers({ "Content-Type": "application/json" });
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const res = await fetch(`${API_BASE}/businesses/${bizId}/chat/speak`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        text,
        language: opts?.language ?? "auto",
        voice_gender: opts?.voice_gender ?? "female",
      }),
    });
    if (!res.ok) throw new Error("Voice synthesis unavailable");
    return res.blob();
  },
  referralEligibility: (bizId: string) =>
    apiFetch<{ eligible: boolean; health_score: number; health_band: string; shortfall_predicted: boolean; data_coverage_days: number; reasons: string[] }>(
      `/businesses/${bizId}/referral/eligibility`
    ),
  referralOptIn: (bizId: string, consent_id: string) =>
    apiFetch<{ referral_request_id: string; status: string; lsp_notice: string; offers: LendingOffer[] }>(
      `/businesses/${bizId}/referral/opt-in`,
      { method: "POST", body: JSON.stringify({ consent_id, owner_confirmed: true }) }
    ),
  getNotifications: (bizId: string) =>
    apiFetch<{
      business_id: string;
      business_name: string;
      unread_count: number;
      preference: {
        business_id: string;
        whatsapp_number?: string | null;
        daily_whatsapp_enabled: boolean;
        report_time_ist: string;
        language: string;
        updated_at: string;
      };
      trend_markers: {
        as_of_date: string;
        latest_tx_date: string;
        day_inflow_inr: number;
        day_outflow_inr: number;
        day_net_inr: number;
        day_tx_count: number;
        inflow_delta_pct: number;
        inflow_trend: string;
        net_trend: string;
        opening_balance_inr: number;
        lowest_balance_inr: number;
        lowest_balance_date: string;
        first_shortfall_day?: number | null;
        health_score: number;
        health_band_label: string;
        overdue_count: number;
        overdue_total_inr: number;
        top_action: string;
      };
      report_preview: string;
      wa_me_url: string;
      logs: Array<{
        id: string;
        channel: string;
        title: string;
        summary_text: string;
        trend_markers: Record<string, unknown>;
        delivery_status: string;
        created_at: string;
      }>;
    }>(`/businesses/${bizId}/notifications`),
  updateNotificationPreferences: (
    bizId: string,
    body: { whatsapp_number?: string; daily_whatsapp_enabled: boolean; report_time_ist: string; language: "en" | "hi" }
  ) =>
    apiFetch(`/businesses/${bizId}/notifications/preferences`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  sendDailyWhatsapp: (bizId: string) =>
    apiFetch<{
      log_id: string;
      delivery_status: string;
      report_text: string;
      wa_me_url: string;
      trend_markers: Record<string, unknown>;
    }>(`/businesses/${bizId}/notifications/send-whatsapp`, { method: "POST" }),
  markNotificationRead: (bizId: string, logId: string) =>
    apiFetch<{ status: string }>(`/businesses/${bizId}/notifications/${logId}/read`, { method: "POST" }),
  downloadDailyReportBlob: async (bizId: string): Promise<Blob> => {
    const token = getToken();
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const res = await fetch(`${API_BASE}/businesses/${bizId}/notifications/daily-report/document`, { headers });
    if (!res.ok) throw new Error("Failed to download daily report");
    return res.blob();
  },
  getLatestRelease: () =>
    apiFetch<{
      id: string;
      version: string;
      title: string;
      release_type: string;
      status: string;
      changelog: string;
      feature_flags: Record<string, boolean>;
      created_by: string;
      published_at: string;
    }>("/releases/latest"),
  listReleases: () =>
    apiFetch<
      Array<{
        id: string;
        version: string;
        title: string;
        release_type: string;
        status: string;
        changelog: string;
        feature_flags: Record<string, boolean>;
        created_by: string;
        published_at: string;
      }>
    >("/releases"),
  createRelease: (body: {
    version: string;
    title: string;
    release_type: "monthly" | "market_update" | "hotfix";
    status: "published" | "staged" | "archived";
    changelog: string;
    feature_flags: Record<string, boolean>;
  }) =>
    apiFetch("/releases", { method: "POST", body: JSON.stringify(body) }),
  updateRelease: (
    releaseId: string,
    body: { status?: "published" | "staged" | "archived"; changelog?: string; feature_flags?: Record<string, boolean> }
  ) =>
    apiFetch(`/releases/${releaseId}`, { method: "PATCH", body: JSON.stringify(body) }),
};
