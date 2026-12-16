# FounderOS Phase 5 — Deployment & Release Engineering Runbook

## 1. Pre-Flight Checklist
1. Copy `.env.example` to `.env` and populate production secrets:
   - `POSTGRES_PASSWORD` (strong random secret)
   - `JWT_SECRET_KEY` (64-char hex)
   - `AUDIT_HMAC_SECRET` (distinct 64-char hex for PII-free `statutory_audit_ledger` hashing)
   - `CELERY_TASK_ALWAYS_EAGER=false` (enables async `worker_io` and `worker_ml` containers)
   - `OPENAI_API_KEY` (optional; leave empty to run deterministic verified plain-English templates)
2. Verify PostgreSQL 15 initializes with `docs/schema.sql` (`FORCE ROW LEVEL SECURITY` on all 11 tenant tables, ingestion idempotency constraints, and decoupled `statutory_audit_ledger`).

## 2. Local Container Stack (Docker Compose)
```bash
cp .env.example .env
docker compose up --build -d
```
Services started:
- `db` (`postgres:15-alpine`, port `5432`)
- `redis` (`redis:7-alpine`, port `6379`)
- `backend` (`uvicorn backend.src.main:app`, port `8000`)
- `worker_io` (`celery ... worker -Q io_queue --concurrency=4`) — handles AA sync / IO tasks
- `worker_ml` (`celery ... worker -Q ml_queue --concurrency=2`) — handles Prophet / scoring tasks
- `frontend` (Next.js standalone, port `3000`)

## 3. Smoke Verification
Run the automated smoke test against the live stack:
```bash
python infra/smoke_check.py --base-url http://localhost:8000
```
Expected checks:
1. `GET /health` -> `200 {"status": "ok"}`
2. `GET /ready` -> `200 {"status": "ready", "db": "ok", "redis": "ok"}`
3. Register user -> Create retail business -> Grant DPDP consent -> Load `retail_daily` sample -> Fetch `/dashboard` (56-day series, finite JSON, ranked actions) -> Verify out-of-scope chat refusal -> Execute DPDP `DELETE /data`.

## 4. Cloud Deployment (AWS ECS Fargate — Review III Fig 3.3)
1. Provision RDS PostgreSQL 15 + ElastiCache Redis 7 inside private VPC subnets.
2. Apply `docs/schema.sql` once via `psql` using a migration role; create a **non-superuser** application DB role (`founderos_app`) so PostgreSQL `FORCE ROW LEVEL SECURITY` applies cleanly to every backend request.
3. Build & push `backend/Dockerfile` and `frontend/Dockerfile` to Amazon ECR.
4. Deploy 4 ECS Fargate services: `frontend`, `backend`, `worker-io` (`-Q io_queue`), `worker-ml` (`-Q ml_queue`).
5. Route `ALB` -> `frontend` (`/`) and `backend` (`/api/*`, `/health`, `/ready`).

## 5. Rollback Procedure
- **App/Worker Rollback:** Re-point ECS task definition to previous ECR image tag (`aws ecs update-service --force-new-deployment`).
- **Schema Safety:** Never drop `statutory_audit_ledger` during app rollbacks; all additive schema migrations must remain backward-compatible with `N-1` containers.
