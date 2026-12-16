# FounderOS Phase 6 — Post-Launch Maintenance & Continuous Iteration Loop

## 1. Production Monitoring & Alert Thresholds

| Signal | Target / Healthy | Alert Threshold | Remediation Loop |
|---|---|---|---|
| **API Read Latency (`GET /dashboard`)** | `< 50ms` (Redis hit) | `p95 > 300ms` | Inspect Redis hit rate (`fos:dash:*`), verify Prophet is never running on web workers. |
| **Queue Starvation (`io_queue` vs `ml_queue`)** | Queue depth `< 10` | `io_queue > 50` or `ml_queue` age `> 60s` | Scale `worker_ml` replicas independently without touching `worker_io`. |
| **Forecast Drift (Rolling WAPE on Live Data)** | Outflow `< 15%`, Daily-cash Inflow `< 15%` | Outflow `> 20%` over 14d window | Recalibrate `inflow_haircut` (default `10%`) and holiday windows in `ml_engine/calendar_in.py`. |
| **LLM Grounding Fallback Rate** | `< 5%` of narrations | `> 15%` fallback triggers | Inspect `violations` logs (`ungrounded_unit_shorthand`, `ungrounded_inr`), tighten prompt/temperature. |
| **DPDP Erasure & Consent Failures** | `0` failed erasures | Any `5xx` on `DELETE /data` | Page on-call immediately; verify `statutory_audit_ledger` receipt logged. |
| **Security Dependency Advisories** | `0` critical CVEs | Upgrade `next@14.2.18` -> patched `14.2.x` / `15.x` | Scheduled immediate patch PR (`npm audit fix` + `next build` regression test). |

## 2. Model Calibration & Retraining Loop
1. **Real-Data Pilot Calibration (Review III Sec 5.3):** Collect 5–10 consenting MSMEs across daily-cash and invoice-driven segments; run rolling-origin backtest on held-out weeks to re-calibrate `inflow_haircut` and Health Score band boundaries (`40 / 60 / 80`).
2. **Seasonal Naive Parity:** Once an MSME crosses 364 days of history, monitor `snaive_risk_flag` vs Prophet shortfall precision/recall quarterly before blending weights.

## 3. Prioritized Iteration Backlog (`v1.1` → `v2.0`)
- **v1.1 (Immediate Post-Launch Security & DX):**
  - Patch `next` to resolve `security-update-2025-12-11` advisory flagged during `npm install`.
  - Add Alembic migration scripts synced with `docs/schema.sql`.
  - Add PostgreSQL RLS integration test suite running against containerized Postgres 15 (`founderos_app` non-superuser role).
- **v1.2 (MSME Retention & Receivables Accuracy):**
  - Conformal prediction intervals for calibrated 80%/90% `p10–p90` cones on real MSME data.
  - WhatsApp/PDF bank statement parser & one-tap invoice payment reminder drafts (owner-approved).
- **v2.0 (Regulated Scale & Partner Ecosystem):**
  - Swap `AASandboxAdapter` with live Regulated Partner-FIU / Sahamati TSP integration.
  - Regional-language voice input (Hindi, Bengali, Tamil) over the grounded `SignalSummaryPayload` layer.
  - Live NBFC/Bank LOS webhook integration under RBI Digital Lending Directions (2025).
