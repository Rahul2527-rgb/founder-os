"""Data ingestion endpoints: CSV transactions, CSV invoices, curated samples, AA sandbox sync."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from ...core.redis_client import get_cache
from ...core.security import get_owned_business
from ...db.models import Business, ConsentRecord, Invoice
from ...db.session import get_db
from ...schemas.api import IngestionResultResponse, SampleIngestRequest
from ...services.ingestion import (
    ingest_invoices_csv,
    ingest_transactions_csv,
    load_sample_dataset,
)
from ...services.pipeline import invalidate_dashboard_cache, run_forecast_and_persist
from ...worker.tasks import aa_sandbox_sync_task, run_forecast_pipeline_task

router = APIRouter(prefix="/businesses/{business_id}", tags=["ingestion"])


def _require_active_consent(db: Session, business_id) -> ConsentRecord:
    now = datetime.now(timezone.utc)
    consents = (
        db.query(ConsentRecord)
        .filter(
            ConsentRecord.business_id == business_id,
            ConsentRecord.purpose == "cashflow_forecasting",
            ConsentRecord.status == "active",
        )
        .all()
    )
    for c in consents:
        exp = c.expires_at if c.expires_at.tzinfo else c.expires_at.replace(tzinfo=timezone.utc)
        if exp > now:
            return c
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Active DPDP consent for 'cashflow_forecasting' is required before ingesting financial data.",
    )


@router.post("/ingest/transactions", response_model=IngestionResultResponse)
async def upload_transactions_csv(
    file: UploadFile = File(...),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> IngestionResultResponse:
    _require_active_consent(db, biz.id)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
    res = ingest_transactions_csv(db, biz, content, idempotency_key=idempotency_key)
    invalidate_dashboard_cache(biz.id)
    if res.inserted > 0:
        run_forecast_and_persist(db, biz)
    return res


@router.post("/ingest/invoices", response_model=IngestionResultResponse)
async def upload_invoices_csv(
    file: UploadFile = File(...),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> IngestionResultResponse:
    _require_active_consent(db, biz.id)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")
    res = ingest_invoices_csv(db, biz, content, idempotency_key=idempotency_key)
    invalidate_dashboard_cache(biz.id)
    if res.inserted > 0:
        run_forecast_and_persist(db, biz)
    return res


@router.post("/ingest/sample", response_model=IngestionResultResponse)
def ingest_sample(
    req: SampleIngestRequest,
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> IngestionResultResponse:
    _require_active_consent(db, biz.id)
    res = load_sample_dataset(db, biz, preset=req.preset)
    invalidate_dashboard_cache(biz.id)
    run_forecast_and_persist(db, biz)
    return res


@router.post("/aa/sandbox-sync")
def trigger_aa_sandbox_sync(
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    consent = _require_active_consent(db, biz.id)
    handle = consent.aa_consent_handle or f"SANDBOX-{str(biz.id)[:8]}"
    io_job_id = str(uuid4())
    ml_job_id = str(uuid4())
    get_cache().set_json(f"fos:job:{io_job_id}", {"job_id": io_job_id, "status": "queued", "queue": "io_queue"})
    aa_sandbox_sync_task.apply_async(args=[str(biz.id), handle, io_job_id], queue="io_queue")
    run_forecast_pipeline_task.apply_async(args=[str(biz.id), ml_job_id], queue="ml_queue")
    return {"io_job_id": io_job_id, "ml_job_id": ml_job_id, "status": "queued"}


@router.get("/invoices")
def list_invoices(
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.query(Invoice).filter(Invoice.business_id == biz.id).order_by(Invoice.due_date.asc()).all()
    return [
        {
            "id": str(r.id),
            "invoice_number": r.invoice_number,
            "direction": r.direction,
            "counterparty_name": r.counterparty_name,
            "issue_date": r.issue_date.isoformat(),
            "due_date": r.due_date.isoformat(),
            "amount_inr": float(r.amount_inr),
            "paid_amount_inr": float(r.paid_amount_inr),
            "outstanding_inr": round(float(r.amount_inr) - float(r.paid_amount_inr), 2),
            "status": r.status,
        }
        for r in rows
    ]
