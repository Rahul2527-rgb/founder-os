# FounderOS — AI-Powered Cash-Flow & Working Capital Action Copilot

An action-first cash-flow forecasting, working-capital copilot, and RBI/DPDP-compliant MSME platform built on Review III's empirical benchmarks.

## Architecture & Key Modules
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — System design, Review III alignment, RLS, separated Celery queues (`io_queue` / `ml_queue`), and grounded AI verifier.
- [schema.sql](docs/schema.sql) — Canonical PostgreSQL 15 DDL with `FORCE ROW LEVEL SECURITY`, ingestion idempotency constraints, and decoupled `statutory_audit_ledger`.
- `ml_engine/` — Deterministic Prophet outflows + configurable inflow haircut (`10%`), seasonal naive (`364d`) benchmark, receivables aging engine, 5-component Business Health Score, ranked `"WHAT + WHY"` rules, and strict numeric + unit parity verifier.
- `backend/` — FastAPI + SQLAlchemy 2.0 + Celery (`io_queue` / `ml_queue`) + AA `StandardFinancialEvent` adapter + RBI Digital Lending (2025) LSP/KFS adapter.
- `frontend/` — Next.js 14 + TypeScript + Tailwind CSS dashboard, SVG confidence range chart, receivables ledger, grounded chat drawer, referral KFS modal, and DPDP privacy center.

## Quick Start (Docker Compose)
```bash
cp .env.example .env
docker compose up --build
```
- Frontend: `http://localhost:3000`
- Backend API Docs: `http://localhost:8000/docs`
- Health / Readiness: `GET /health`, `GET /ready`
