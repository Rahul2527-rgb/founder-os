"""RBI Digital Lending Directions (2025) compliant Working-Capital Referral endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...adapters.lender_adapter import MockLenderAdapter
from ...core.audit import record_statutory_event
from ...core.security import get_current_user, get_owned_business
from ...db.models import (
    Business,
    ConsentRecord,
    ForecastRun,
    HealthScoreSnapshot,
    LendingOffer,
    ReferralRequest,
    User,
)
from ...db.session import get_db
from ...schemas.api import (
    LendingOfferResponse,
    ReferralEligibilityResponse,
    ReferralOffersResponse,
    ReferralOptInRequest,
)
from ...services.pipeline import run_forecast_and_persist

router = APIRouter(prefix="/businesses/{business_id}/referral", tags=["lending-referral"])

LSP_NOTICE = (
    "FounderOS acts solely as a Lending Service Provider (LSP). Offers are ranked neutrally by APR ascending. "
    "All fees are borne by the regulated lender; loans disburse directly to your bank account with a statutory cooling-off period."
)


def _evaluate_eligibility(db: Session, biz: Business) -> tuple[bool, float, str, bool, int, list[str], float]:
    fc = (
        db.query(ForecastRun)
        .filter(ForecastRun.business_id == biz.id)
        .order_by(ForecastRun.created_at.desc())
        .first()
    )
    if fc is None:
        fc = run_forecast_and_persist(db, biz)
    hs = db.query(HealthScoreSnapshot).filter(HealthScoreSnapshot.forecast_run_id == fc.id).first()

    score = float(hs.score)
    band = hs.band
    shortfall = fc.first_shortfall_day is not None
    cov = fc.data_coverage_days
    reasons: list[str] = []

    if cov < 28:
        reasons.append(f"Minimum 28 days of financial history required (currently {cov} days).")
    if score < 60.0:
        reasons.append(f"Business Health Score must be at least 60 (currently {score:.0f}).")
    if shortfall:
        reasons.append(f"Cash shortfall projected on day {fc.first_shortfall_day}; stabilize near-term cash first.")

    eligible = len(reasons) == 0
    if eligible:
        reasons.append("Meets Review III referral gate: Health Score >= 60, no projected 56-day shortfall, >= 28 days history.")

    monthly_out = sum(float(d["forecast_outflow_inr"]) for d in fc.daily_series[:28])
    return eligible, score, band, shortfall, cov, reasons, monthly_out


@router.get("/eligibility", response_model=ReferralEligibilityResponse)
def check_eligibility(
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> ReferralEligibilityResponse:
    eligible, score, band, shortfall, cov, reasons, _ = _evaluate_eligibility(db, biz)
    return ReferralEligibilityResponse(
        eligible=eligible,
        health_score=score,
        health_band=band,
        shortfall_predicted=shortfall,
        data_coverage_days=cov,
        reasons=reasons,
    )


@router.post("/opt-in", response_model=ReferralOffersResponse)
def submit_referral_opt_in(
    req: ReferralOptInRequest,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReferralOffersResponse:
    if not req.owner_confirmed:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Explicit owner confirmation is required.")

    consent = (
        db.query(ConsentRecord)
        .filter(
            ConsentRecord.id == req.consent_id,
            ConsentRecord.business_id == biz.id,
            ConsentRecord.purpose == "lending_referral",
            ConsentRecord.status == "active",
        )
        .first()
    )
    if consent is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active DPDP consent for 'lending_referral' is required.",
        )

    eligible, score, _, shortfall, _, reasons, monthly_out = _evaluate_eligibility(db, biz)
    if not eligible:
        raise HTTPException(status_code=422, detail=" ".join(reasons))

    now = datetime.now(timezone.utc)
    ref_req = ReferralRequest(
        business_id=biz.id,
        consent_id=consent.id,
        eligibility_passed=True,
        eligibility_reasons=reasons,
        score_at_request=score,
        shortfall_predicted=shortfall,
        owner_opted_in=True,
        opted_in_at=now,
        status="offers_received",
    )
    db.add(ref_req)
    db.flush()

    raw_offers = MockLenderAdapter().request_offers(biz.archetype, score, monthly_out)
    offer_responses: list[LendingOfferResponse] = []
    for idx, ro in enumerate(raw_offers, start=1):
        row = LendingOffer(
            business_id=biz.id,
            referral_request_id=ref_req.id,
            lender_name=ro.lender_name,
            product_name=ro.product_name,
            sanction_amount_inr=ro.sanction_amount_inr,
            tenure_days=ro.tenure_days,
            annual_interest_rate_pct=ro.annual_interest_rate_pct,
            apr_pct=ro.apr_pct,
            processing_fee_inr=ro.processing_fee_inr,
            cooling_off_days=ro.cooling_off_days,
            kfs_payload=ro.kfs_payload,
            kfs_url=ro.kfs_url,
            display_rank=idx,
        )
        db.add(row)
        db.flush()
        offer_responses.append(
            LendingOfferResponse(
                id=row.id,
                lender_name=row.lender_name,
                product_name=row.product_name,
                sanction_amount_inr=float(row.sanction_amount_inr),
                tenure_days=row.tenure_days,
                annual_interest_rate_pct=float(row.annual_interest_rate_pct),
                apr_pct=float(row.apr_pct),
                processing_fee_inr=float(row.processing_fee_inr),
                cooling_off_days=row.cooling_off_days,
                kfs_payload=row.kfs_payload,
                kfs_url=row.kfs_url,
                display_rank=row.display_rank,
            )
        )

    record_statutory_event(
        db,
        business_id=biz.id,
        actor_id=current_user.id,
        regulation_scope="rbi_dl_2025",
        event_type="lending_referral_offers_presented",
        payload={
            "referral_request_id": str(ref_req.id),
            "consent_id": str(consent.id),
            "offer_count": len(offer_responses),
            "aprs_pct": [o.apr_pct for o in offer_responses],
        },
    )
    db.commit()

    return ReferralOffersResponse(
        referral_request_id=ref_req.id,
        status=ref_req.status,
        lsp_notice=LSP_NOTICE,
        offers=offer_responses,
    )
