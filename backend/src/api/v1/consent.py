"""DPDP Rules 2025 Consent Ledger, Revocation, and Decoupled Hard-Erasure endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...core.audit import record_statutory_event
from ...core.security import get_current_user, get_owned_business
from ...db.models import (
    ActionRecommendation,
    Business,
    CashTransaction,
    ChatMessage,
    ConsentRecord,
    ForecastRun,
    HealthScoreSnapshot,
    IngestionBatch,
    Invoice,
    LendingOffer,
    ReferralRequest,
    User,
)
from ...db.session import get_db
from ...schemas.api import ConsentCreateRequest, ConsentResponse
from ...services.pipeline import invalidate_dashboard_cache

router = APIRouter(prefix="/businesses/{business_id}", tags=["dpdp-consent"])


def _to_consent_resp(c: ConsentRecord) -> ConsentResponse:
    return ConsentResponse(
        id=c.id,
        business_id=c.business_id,
        source_type=c.source_type,
        purpose=c.purpose,
        scope_fi_types=c.scope_fi_types,
        status=c.status,
        partner_fiu_id=c.partner_fiu_id,
        aa_consent_handle=c.aa_consent_handle,
        granted_at=c.granted_at,
        expires_at=c.expires_at,
        revoked_at=c.revoked_at,
    )


@router.post("/consent", response_model=ConsentResponse, status_code=status.HTTP_201_CREATED)
def grant_consent(
    req: ConsentCreateRequest,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConsentResponse:
    now = datetime.now(timezone.utc)
    handle = f"AA-HANDLE-{uuid4().hex[:12].upper()}" if req.source_type in ("aa_sandbox", "partner_fiu_aa") else None
    rec = ConsentRecord(
        business_id=biz.id,
        source_type=req.source_type,
        purpose=req.purpose,
        scope_fi_types=list(req.scope_fi_types),
        status="active",
        partner_fiu_id=req.partner_fiu_id,
        aa_consent_handle=handle,
        granted_at=now,
        expires_at=now + timedelta(days=req.duration_days),
    )
    db.add(rec)
    db.flush()
    record_statutory_event(
        db,
        business_id=biz.id,
        actor_id=current_user.id,
        regulation_scope="dpdp_2025",
        event_type="consent_granted",
        payload={
            "consent_id": str(rec.id),
            "purpose": req.purpose,
            "source_type": req.source_type,
            "expires_at": rec.expires_at.isoformat(),
        },
    )
    db.commit()
    db.refresh(rec)
    return _to_consent_resp(rec)


@router.get("/consent", response_model=list[ConsentResponse])
def list_consents(
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> list[ConsentResponse]:
    rows = (
        db.query(ConsentRecord)
        .filter(ConsentRecord.business_id == biz.id)
        .order_by(ConsentRecord.granted_at.desc())
        .all()
    )
    return [_to_consent_resp(r) for r in rows]


@router.post("/consent/{consent_id}/revoke", response_model=ConsentResponse)
def revoke_consent(
    consent_id: UUID,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConsentResponse:
    rec = (
        db.query(ConsentRecord)
        .filter(ConsentRecord.id == consent_id, ConsentRecord.business_id == biz.id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consent record not found")
    now = datetime.now(timezone.utc)
    rec.status = "revoked"
    rec.revoked_at = now
    record_statutory_event(
        db,
        business_id=biz.id,
        actor_id=current_user.id,
        regulation_scope="dpdp_2025",
        event_type="consent_revoked",
        payload={"consent_id": str(rec.id), "purpose": rec.purpose, "revoked_at": now.isoformat()},
    )
    db.commit()
    db.refresh(rec)
    return _to_consent_resp(rec)


@router.delete("/data")
def erase_business_financial_data(
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """DPDP Right to Erasure: hard-delete all operational/PII financial rows while preserving
    decoupled, PII-free statutory compliance records in statutory_audit_ledger."""
    now = datetime.now(timezone.utc)

    deleted_counts = {
        "action_recommendations": db.query(ActionRecommendation).filter(ActionRecommendation.business_id == biz.id).delete(),
        "health_score_snapshots": db.query(HealthScoreSnapshot).filter(HealthScoreSnapshot.business_id == biz.id).delete(),
        "forecast_runs": db.query(ForecastRun).filter(ForecastRun.business_id == biz.id).delete(),
        "cash_transactions": db.query(CashTransaction).filter(CashTransaction.business_id == biz.id).delete(),
        "invoices": db.query(Invoice).filter(Invoice.business_id == biz.id).delete(),
        "ingestion_batches": db.query(IngestionBatch).filter(IngestionBatch.business_id == biz.id).delete(),
        "chat_messages": db.query(ChatMessage).filter(ChatMessage.business_id == biz.id).delete(),
        "lending_offers": db.query(LendingOffer).filter(LendingOffer.business_id == biz.id).delete(),
        "referral_requests": db.query(ReferralRequest).filter(ReferralRequest.business_id == biz.id).delete(),
    }

    consents = db.query(ConsentRecord).filter(ConsentRecord.business_id == biz.id).all()
    for c in consents:
        c.status = "deleted"
        c.deleted_at = now

    receipt = record_statutory_event(
        db,
        business_id=biz.id,
        actor_id=current_user.id,
        regulation_scope="dpdp_2025",
        event_type="dpdp_hard_erasure",
        payload={"erased_at": now.isoformat(), "counts": deleted_counts},
    )
    db.commit()
    invalidate_dashboard_cache(biz.id)
    return {
        "status": "erased",
        "erasure_receipt_id": str(receipt.id),
        "deleted_counts": deleted_counts,
    }
