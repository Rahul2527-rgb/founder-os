# FounderOS v1 MVP — System Architecture & Technical Design (Phase 2)

> **Phase 2 Gate Status:** Hardened after Adversarial Critique (Loop Steps 1–4).  
> **Ground Truth Preserved:** Review III empirical benchmarks (Prophet outflows + configurable inflow haircut + seasonal naive benchmark; XGBoost/Ensemble pruned; receivables ledger for invoice-driven MSMEs; AA Partner-FIU, RBI Digital Lending Directions 2025, and DPDP Rules 2025 boundaries).

---

## 1. High-Level System Architecture & Service Boundaries

FounderOS is organized as a clean 4-service monorepo (`frontend/`, `backend/`, `ml_engine/`, `infra/`), containerized on **Python 3.11** (backend + ML) and **Node 20** (Next.js) with **PostgreSQL 15** and **Redis 7**.

```mermaid
flowchart LR
    U["MSME Owner (Browser)"] --> FE["Next.js 14 Web App (Tailwind + Range Charts)"]
    FE -->|HTTPS / JWT| API["FastAPI Backend (Auth, DPDP Consent, Ingestion, Chat, Referral)"]
    API -->|SQLAlchemy 2.0| PG["PostgreSQL 15 (Ledger, Invoices, Consents, Forecasts, Audits)"]
    API -->|Cache & Rate Limit| RD["Redis 7 (Dashboard Cache, Job State, Celery Broker)"]
    API -->|Enqueue / Inline Eager| ML["ML & Signal Worker (Prophet, Seasonal Naive, Receivables, Health Score, Rules)"]
    ML --> PG
    API -->|Structured Payload Only| LLM["LLM Explainer + Numeric Post-Check (OpenAI / Gemini / Template Fallback)"]
    API -.->|Adapter Interface| AA["AA Sandbox / Regulated Lender FIU Adapter"]
    API -.->|LSP Neutral Referral| LP["Mock Regulated Lending Partner (KFS + Offers)"]
```

### Core Architectural Invariants
1. **Strict Calculation vs. Explanation Split:** Deterministic Python services (`ml_engine/`) compute **every** number (forecasts, shortfalls, health scores, action rankings). The LLM **never** performs arithmetic, forecasts, or credit decisions—it only narrates a verified JSON payload, followed by a strict numeric **and exact unit parity** post-check verifier with deterministic template fallback.
2. **Non-Blocking Read Path & Separated Celery Queues:** `GET /api/v1/businesses/{id}/dashboard` never fits Prophet synchronously. It serves persisted `ForecastRun` + `HealthScoreSnapshot` + `ActionRecommendation` records cached in Redis (`<30ms` target). Background work is split across **two dedicated Celery queues** (`io_queue` for CSV/AA ingestion & webhooks; `ml_queue` for CPU-bound Prophet/scoring) so heavy ML jobs never starve IO ingestion (with `CELERY_TASK_ALWAYS_EAGER=true` supported for single-process tests).
3. **Database-Enforced Tenant Isolation (PostgreSQL RLS + IDOR Guard):** Every tenant table (`businesses`, `consent_records`, `ingestion_batches`, `cash_transactions`, `invoices`, `forecast_runs`, `health_score_snapshots`, `action_recommendations`, `referral_requests`, `lending_offers`, `chat_messages`) enforces **PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`)** bound to `SET LOCAL app.current_user_id`, layered underneath the FastAPI `get_owned_business` dependency.
4. **Ingestion Idempotency & Standardized AA Financial Event Schema:** `ingestion_batches` enforces `UNIQUE(business_id, idempotency_key)` and `UNIQUE(business_id, source_type, payload_sha256)`, while `cash_transactions` enforces `UNIQUE(business_id, dedup_hash)` and partial `UNIQUE(business_id, source, external_ref)`. All AA/CSV/sample inflows normalize through a canonical `StandardFinancialEvent` contract (`INR`, `DEPOSIT`/`GST`/`INVOICE`, `CREDIT`/`DEBIT`, ISO timestamps).
5. **Zero-`NaN` JSON Contract:** All API schemas validate floating-point outputs with a finite-float guard (`NaN`/`Inf` rejected or coerced to `null` before serialization), fixing the `metrics.json` defect observed in Review III.
6. **Regulated Partner Boundaries & Decoupled Statutory Retention:**
   - **Account Aggregator:** Unregulated startups cannot register as FIUs. v1 supports `csv_upload` + `sample` immediately and ships an `AAAdapter` interface implemented by a deterministic `AASandboxAdapter` (ready to swap for a regulated Lender/TSP FIU proxy).
   - **RBI Digital Lending Directions (2025):** FounderOS operates strictly as an LSP/tech provider: never pools funds, charges zero borrower fees, presents multiple matching offers neutrally (sorted by APR ascending), and renders a **Key Facts Statement (KFS)** before user decision.
   - **DPDP Rules (2025) vs. Statutory Audit Retention:** Purpose-bound `consent_records`, explicit revocation, and hard-erasure (`DELETE /api/v1/businesses/{id}/data`) purge all personal/operational tenant tables while leaving **no FK cascade** to `statutory_audit_ledger`—which retains only PII-free cryptographic hashes (`tenant_ref_hash`, `actor_ref_hash`), KFS snapshots, and DPDP erasure receipts for statutory 8-year audit compliance.

---

## 2. Monorepo Directory Structure

```text
founder-os/
├── backend/
│   ├── alembic/                  # DB migrations
│   ├── src/
│   │   ├── main.py               # FastAPI app, lifespan, health/ready, finite JSON checks
│   │   ├── config.py             # Pydantic BaseSettings (.env)
│   │   ├── db/
│   │   │   ├── session.py        # SQLAlchemy engine & session dependency
│   │   │   └── models.py         # ORM models matching docs/schema.sql
│   │   ├── core/
│   │   │   ├── security.py       # Password hashing (bcrypt/pbkdf2), JWT, IDOR guard
│   │   │   ├── redis_client.py   # Dashboard cache, rate limiter, cache invalidation
│   │   │   └── audit.py          # Immutable audit logger
│   │   ├── adapters/
│   │   │   ├── aa_adapter.py     # Abstract AAAdapter + AASandboxAdapter
│   │   │   └── lender_adapter.py # Abstract LenderAdapter + MockLenderAdapter (KFS)
│   │   ├── services/
│   │   │   ├── ingestion.py      # CSV/XLSX parser, validation, idempotent dedup_hash
│   │   │   ├── pipeline.py       # Orchestrates ml_engine -> DB persistence -> cache clear
│   │   │   ├── explainer.py      # LLM client + numeric post-check + template fallback
│   │   │   └── chat.py           # Grounded RAG over pre-computed snapshots + refusal guard
│   │   ├── schemas/              # Pydantic v2 request/response models (FiniteFloat)
│   │   └── api/v1/               # Modular routers (auth, businesses, consent, ingest, forecast, chat, referral)
│   ├── Dockerfile
│   └── requirements.txt
├── ml_engine/
│   ├── __init__.py
│   ├── contracts.py              # Pure dataclasses / Pydantic IO (DB-agnostic!)
│   ├── calendar_in.py            # Multi-year Indian festival, Holi & statutory payment calendar
│   ├── forecaster.py             # Tiered cold-start + Prophet + Seasonal Naive + uncertainty cones
│   ├── receivables.py            # Customer lag estimation & open-invoice collection schedule
│   ├── health_score.py           # Review III 5-component score + coarse bands + coverage flags
│   └── actions.py                # Deterministic ranked "WHAT + WHY" rule engine
├── frontend/
│   ├── src/app/                  # Next.js 14 App Router pages (/login, /onboarding, /dashboard, /receivables, /referral, /privacy)
│   ├── src/components/           # CashRangeChart, HealthBandCard, ActionFeed, GroundedChatDrawer, KFSModal
│   ├── src/lib/api.ts            # Typed API client
│   └── Dockerfile
├── tests/
│   ├── unit/                     # Cold-start, zero-div, receivables, grounding post-check, NaN safety
│   ├── integration/              # End-to-end API flows (auth -> consent -> ingest -> forecast -> chat -> referral -> DPDP delete)
│   └── benchmarks/               # Review III parity & regression check (fixed seeds)
├── docs/
│   ├── ARCHITECTURE.md           # This document
│   └── schema.sql                # Canonical PostgreSQL 15 DDL
├── docker-compose.yml
└── .env.example
```

---

## 3. PostgreSQL Schema & Redis Caching Design

Full DDL is defined in [schema.sql](file:///c:/Users/nathr/founder-os/docs/schema.sql). Key design choices:

| Table | Purpose & Key Constraints |
|---|---|
| `users` | Owner credentials (`id`, `email` unique, `password_hash`, `full_name`). |
| `businesses` | Profile (`archetype`, `revenue_mode`: `daily_cash` \| `invoice_driven` \| `hybrid`), `opening_balance_inr`, `balance_as_of`, `inflow_haircut` (`0.000`–`0.300`, default `0.100`), `overdraft_limit_inr`. |
| `consent_records` | DPDP & AA consent ledger (`source_type`, `purpose`, `scope_fi_types`, `status`: `pending` \| `active` \| `revoked` \| `expired` \| `deleted`, `expires_at`, `revoked_at`, `deleted_at`). Active ingestion/referral checks require valid non-expired consent. |
| `cash_transactions` | Normalized inflows/outflows (`tx_date`, `direction`, `amount_inr > 0`, `category`, `counterparty`, `source`, `dedup_hash`). `UNIQUE (business_id, dedup_hash)` makes overlapping CSV re-uploads idempotent. |
| `invoices` | Open & historical receivables/payables (`direction`: `receivable` \| `payable`, `invoice_number`, `counterparty_name`, `issue_date`, `due_date`, `amount_inr`, `paid_amount_inr`, `paid_date`, `status`). `UNIQUE (business_id, direction, invoice_number)`. |
| `forecast_runs` | Persisted 56-day run (`model_tier`, `haircut_applied`, `data_coverage_days`, `confidence_tier`, `first_shortfall_day`, `first_shortfall_date`, `lowest_balance_inr`, `lowest_balance_date`, `snaive_risk_flag`, `daily_series` JSONB with `p10`/`base`/`p90`). |
| `health_score_snapshots` | Persisted score (`score`, `band`, `band_label`, `lowest_component`, `components`, `raw_metrics`, `is_partial`). |
| `action_recommendations` | Ranked actions (`rank`, `urgency`, `category`, `impact_inr`, `target_date`, `action_title`, `why_summary`, `structured_payload`, `grounded_explanation`, `explanation_source`, `status`). |
| `referral_requests` & `lending_offers` | Opt-in gate record + neutral lender offers (`apr_pct`, `kfs_payload` JSONB, `cooling_off_days`, `display_rank`). |
| `chat_messages` & `audit_logs` | Grounded Q&A log (`cited_metrics`, `guardrail_status`) + compliance audit trail (`audit_logs` stores **zero PII** so DPDP erasure leaves an immutable, anonymized deletion receipt). |

### Redis Usage
- `fos:dash:{business_id}` -> serialized `DashboardResponse` JSON, `TTL = 900s` (explicitly deleted on any transaction/invoice ingestion, haircut/balance update, consent change, or action status update).
- `fos:job:{job_id}` -> forecast job progress JSON (`pending` | `running` | `completed` | `failed`), `TTL = 3600s`.
- `fos:rl:chat:{user_id}` -> fixed-window counter (`20 req / 60s`) to cap LLM spend and abuse.

---

## 4. FastAPI Endpoint Contracts (v1)

All responses use `application/json` with strict `FiniteFloat` validation (no `NaN`/`Infinity`). Error envelope:
```json
{ "error": { "code": "VALIDATION_ERROR", "message": "...", "details": [] } }
```

| Group | Method & Path | Key Request / Response Behavior |
|---|---|---|
| **Health** | `GET /health`, `GET /ready` | `/health` liveness (`200 OK`); `/ready` checks PostgreSQL `SELECT 1` + Redis `PING` (`503` if degraded). |
| **Auth** | `POST /api/v1/auth/register`<br>`POST /api/v1/auth/login`<br>`GET /api/v1/auth/me` | Email + password -> Bearer JWT (`HS256`, configurable expiry). |
| **Business** | `POST /api/v1/businesses`<br>`GET /api/v1/businesses/{id}`<br>`PATCH /api/v1/businesses/{id}` | Create/update profile (`archetype`, `revenue_mode`, `opening_balance_inr`, `balance_as_of`, `inflow_haircut` ∈ `[0.0, 0.3]`). `PATCH` triggers cache invalidation & optional re-forecast. |
| **DPDP & AA** | `POST /api/v1/businesses/{id}/consent`<br>`GET /api/v1/businesses/{id}/consent`<br>`POST /api/v1/businesses/{id}/consent/{cid}/revoke`<br>`DELETE /api/v1/businesses/{id}/data` | Grant/revoke purpose-bound consent. `DELETE .../data` executes DPDP Right to Erasure: purges financial/PII rows, marks consents `deleted`, writes anonymized audit receipt. |
| **Ingestion** | `POST /api/v1/businesses/{id}/ingest/transactions`<br>`POST /api/v1/businesses/{id}/ingest/invoices`<br>`POST /api/v1/businesses/{id}/ingest/sample`<br>`POST /api/v1/businesses/{id}/aa/sandbox-sync` | CSV upload returns `{ inserted, skipped_duplicates, rejected_rows: [{row, reason}] }`. `sample` supports `retail_daily` or `service_invoiced` presets. Requires active `cashflow_forecasting` consent. |
| **Forecast & Dashboard** | `POST /api/v1/businesses/{id}/forecast/run`<br>`GET /api/v1/businesses/{id}/jobs/{job_id}`<br>`GET /api/v1/businesses/{id}/dashboard`<br>`PATCH /api/v1/businesses/{id}/actions/{aid}` | `dashboard` returns cached `DashboardResponse`: `business_meta`, `data_coverage` (`days`, `confidence_tier`, `model_tier`), `health_score` (`band`, `band_label`, `score`, `lowest_component`, `components`, `is_partial`), `forecast` (`first_shortfall_day`, `lowest_balance_inr`, `high_confidence_window_days: 21`, `series: [{date, p10, base, p90, inflow, outflow}]`, `snaive_risk_flag`), `actions` (ranked list), `disclaimer`. |
| **Chat** | `POST /api/v1/businesses/{id}/chat` | Input: `{ "message": "..." }`. Output: `{ "answer": "...", "citations": [...], "guardrail_status": "passed" \| "fallback" \| "refused" }`. |
| **Referral** | `GET /api/v1/businesses/{id}/referral/eligibility`<br>`POST /api/v1/businesses/{id}/referral/opt-in` | Checks `score >= 60`, `no_predicted_shortfall`, `data_coverage_days >= 28`, and active consent. `opt-in` requires explicit `owner_confirmed: true`, fetches neutral lender offers + KFS payloads. |

---

## 5. Forecasting, Receivables & Signal Engine (`ml_engine/`)

### 5.1 How Review III Findings Plug into Live App Data

1. **Daily Cash Series Normalization:**
   - Raw `cash_transactions` are aggregated by `tx_date` into a continuous daily index `[min_date .. as_of_date]` with missing calendar days zero-filled (`0.0`).
   - Revenue mode is inferred from archetype (`retail`, `restaurant` -> `daily_cash`; `wholesale`, `service`, `manufacturing` -> `invoice_driven`) unless explicitly overridden.
2. **Cold-Start & Model Tier Routing (Fixing Review III's `<180d` / `<364d` Gaps):**

| History (`days`) | `model_tier` | Inflow Method | Outflow Method | Benchmarks & Score |
|---|---|---|---|---|
| `< 28` | `cold_start_rules` | Known open receivables (if any) or trailing mean | Known open payables + recurring obligation dates | Score `is_partial = true` (runway + concentration only); `confidence = "low"` |
| `28 – 179` | `rolling_baseline` | Weekday 4-week mean (or receivables schedule for `invoice_driven`) × `(1 - haircut)` | Weekday 4-week mean + open payables | Partial 4-component score (omit 90/180d trend if `<180d`, renormalize weights); `confidence = "medium"` |
| `180 – 363` | `prophet_primary` / `prophet_plus_receivables` | Daily-cash: Prophet × `(1 - haircut)`<br>Invoice-driven: **Receivables Schedule (Days 1–30) + discounted conservative baseline (Days 31–56)** | Prophet (weekly seasonality + dynamic India festivals + active DoM regressors `[1,5,10,15,20,28]`) + unbilled open payables | Full 5-component Health Score; `confidence = "high"` (for Days 1–21) |
| `>= 364` | Same + `snaive_benchmark` | Same as above | Same as above | Adds **Seasonal Naive (364-day)** permanent secondary shortfall risk flag (`snaive_risk_flag`) |

3. **Avoiding Inflow Double-Counting in Invoice-Driven Businesses:**
   - For `wholesale`, `service`, and `manufacturing` businesses, Prophet cannot learn lumpy invoice arrivals from transaction history (`WAPE 27%–68%` in Review III).
   - Instead, `receivables.py`:
     - Learns per-counterparty median settlement delay (`paid_date - due_date`, clipped `[0, 45]`, fallback `10` days) from historical `paid` invoices.
     - Projects each `open`/`partial`/`overdue` receivable onto `expected_date = max(as_of + 1, due_date + delay)` with collection reliability weight (`0.90` current, `0.75` overdue `1–30d`, `0.50` overdue `>30d`).
     - Replaces (rather than adds onto) Prophet's transaction-history inflow over the open-invoice horizon (`Days 1–30`) so settled historical invoices are **never double-counted**.
4. **Uncertainty Cones (`p10`, `base`, `p90`):**
   - Computed from trailing 28-day / in-sample daily net-cash residual scale `sigma_daily`, accumulating as `z * sigma_daily * sqrt(day)` (`z = 1.28` for `p10/p90` 80% operational band), plus explicit UI emphasis on **Days 1–21** (`high_confidence_window_days = 21`) per Review III Section 4.5.
5. **Business Health Score Hardening:**
   - Preserves exact Review III weights (`runway 35%`, `margin 25%`, `trend 15%`, `stability 15%`, `lumpiness 10%`).
   - Zero-division guards: `out28 == 0` -> capped `runway = 1.0` (45+ days) if `balance > 0` else `0.0`; `in90 == 0` -> `margin = 0.0` (or `0.0` scaled); `inflow_prev_90 == 0` -> `trend` omitted (`is_partial = true`, remaining weights renormalized to `1.0`).
   - Displayed primarily as coarse bands (`0-40 Critical`, `40-60 Watch`, `60-80 Stable`, `80-100 Strong`), never as an opaque decimal credit score.

---

## 6. Deterministic Action Engine & Grounded AI Pipeline

### 6.1 Ranked Action Rules (`actions.py`)
Candidate actions are generated deterministically, scored by `urgency_weight * impact_inr`, and capped at top 5:
1. **`collect_receivable`:** Overdue or imminent (`<=14d`) receivable invoices when projected minimum balance dips below `7 days` of mean outflow. Action names exact counterparty, invoice count/ID, overdue days, and recoverable `₹` amount.
2. **`extend_payable`:** Shortfall within `21 days` triggered by a single large supplier/payable outflow (`>= 1.5x` median outflow). Suggests requesting a 7-day extension and states exact `₹` balance relief.
3. **`reserve_statutory`:** Upcoming Rent (`1st`), Salary (`1st`/`5th`), Utilities (`10th`), EMI (`15th`), or GST (`20th`) cluster causing balance dip -> exact `₹` ring-fence target.
4. **`trim_discretionary`:** Triggered when `margin90 < 0` or discretionary spend spikes -> quantifies `₹` burn gap.
5. **`working_capital_option`:** Emitted **only** when `score >= 60` and `no_predicted_shortfall` (or mild seasonal bridge with positive margin), pointing strictly to the opt-in neutral referral screen—never pushing predatory credit during acute distress.

### 6.2 Two-Layer Grounded AI + Numeric Post-Check (`explainer.py` & `chat.py`)
1. **Context Construction:** Only the compact `SignalSummaryPayload` (all `₹` amounts rounded to whole INR or 2 decimals, explicit ISO dates, band label, top counterparties, ranked actions) is passed to the LLM (`temperature <= 0.2`). Raw 500-row transaction tables are never stuffed into the prompt.
2. **Scope & Safety Guardrails:** System prompt explicitly forbids: (a) inventing numbers or performing new projections, (b) giving tax-evasion, equity/crypto investment, or legal advice, (c) guaranteeing cash outcomes.
3. **Numeric & Entity Post-Check Verifier (`verify_grounding`):**
   - Extracts all numeric tokens from the LLM response (stripping commas, rejecting ambiguous shorthand like `"k"`, `"L"`, `"lakh"`, `"cr"` unless present verbatim in the payload).
   - Every extracted number must match a value in the payload's `allowed_numbers` set (exact match or integer rounding within `±1.0` of a payload float; calendar day integers `1..31` allowed only when paired with a month present in payload dates; list item ordinals `1..5` allowed only at line start).
   - If **any** ungrounded number appears (or LLM API fails / key missing), the service logs `explanation_source = "deterministic_template"` (or `guardrail_status = "fallback"`) and emits the pre-verified deterministic plain-English template.
4. **Chat Out-of-Scope Refusal:** Queries outside business cash flow, invoices, health score, or working-capital actions (e.g., *"Which stock should I buy?"*, *"Write me a poem"*) are refused cleanly with `guardrail_status = "refused"` and redirected to supported financial metrics.

---

## 7. Frontend UX / Screen Blueprint

1. **`/onboarding` (Guided Setup):** Archetype picker (`Retail`, `Restaurant`, `Wholesale`, `Service`, `Manufacturing`), current bank balance (`₹`), DPDP consent checkbox (explicit purpose + expiry), CSV drag-and-drop (Transactions & Invoices) + 1-click **"Load Sample Indian MSME"** (`Retail Daily-Cash` or `Service Invoice-Driven`).
2. **`/dashboard` (Action-First Command Center):**
   - **Header Strip:** Data Coverage pill (`e.g., 546 days • High Confidence`), **Inflow Haircut slider** (`0%–30%`, default `10%`, live re-run), and *"Early Warning Only — Not a Guarantee"* badge.
   - **Top Row:** Left = **Today & This Week Action Plan** (ranked `"WHAT + WHY"` cards with `₹` impact, date, Done/Dismiss toggles). Right = **Business Health Score Band Card** (`Critical / Watch / Stable / Strong`, 5 component progress bars, plain-English primary bottleneck).
   - **Bottom Row:** **56-Day Cash Position Range Chart** (`p10–p90` shaded band + base projection line, **Days 1–21 High-Confidence Window** highlighted, `₹0` threshold line, Seasonal Naive benchmark toggle when `>=364d`).
3. **`/receivables` (Invoice Ledger):** Open/overdue receivables & payables table, per-customer median delay badge, quick CSV upload.
4. **Grounded Copilot Chat Drawer:** Accessible from dashboard; starter question chips, inline cited metric tags, visible verification badge (`Verified against your ledger`).
5. **`/referral` & `/privacy`:**
   - `/referral`: Transparent eligibility gate readout, explicit owner opt-in toggle, neutral lender offer cards sorted by APR with **Key Facts Statement (KFS)** modal.
   - `/privacy`: DPDP Consent Ledger with active status, expiry, **Revoke Consent**, and **Delete All My Financial Data** (two-step confirmation).

---

## 8. Phase 2 Adversarial Review & Hardening Summary (Loop Steps 3–4)

| Critique Finding | Resolution Patched into Architecture |
|---|---|
| **Double-counting inflows** when combining Prophet history + open receivables for `wholesale`/`service`/`manufacturing`. | `invoice_driven` mode **replaces** Prophet's 30-day inflow prediction with the Receivables Expected-Collection schedule rather than adding on top of historical settlements. |
| **Synchronous Prophet fitting** blocking `GET /dashboard` and risking request timeouts. | Dashboard reads cached Postgres/Redis snapshots only (`<30ms`); Prophet executes in Celery worker (with `ALWAYS_EAGER` toggle for tests) keyed by data hash + haircut. |
| **Numeric post-check loopholes** (`1.4L`, comma formatting, calendar days vs fabricated amounts). | Verifier normalizes commas, forbids ungrounded `"k/L/Cr"` shorthand, validates against payload whitelist (`±1` float rounding tolerance), and falls back cleanly to deterministic templates. |
| **DPDP erasure vs. audit trail conflict** (deleting audit logs erases proof; keeping PII violates erasure). | Erasure hard-deletes all financial/PII tables and writes an anonymized, PII-free `dpdp_data_erasure` receipt in `audit_logs`. |
| **Multi-tenant IDOR risk** across `/api/v1/businesses/{id}/*`. | Mandatory `get_owned_business` FastAPI dependency enforced on every business-scoped route. |
| **Prophet DoM regressor singularity** on short histories (`28–90d`). | Day-of-month regressors (`1, 5, 10, 15, 20, 28`) are dynamically included only when each date has sufficient historical coverage; `<180d` falls back to rolling baseline. |
