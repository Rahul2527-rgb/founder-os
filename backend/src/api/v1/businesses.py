"""Business profile CRUD + haircut/opening-balance configuration."""

from __future__ import annotations

from datetime import date
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from ...core.security import get_current_user, get_owned_business
from ...db.models import Business, User
from ...db.session import get_db, set_rls_context
from ...schemas.api import BusinessCreateRequest, BusinessResponse, BusinessUpdateRequest
from ...services.pipeline import invalidate_dashboard_cache, run_forecast_and_persist

router = APIRouter(prefix="/businesses", tags=["businesses"])

DEFAULT_REVENUE_MODE = {
    "retail": "daily_cash",
    "restaurant": "daily_cash",
    "wholesale": "invoice_driven",
    "service": "invoice_driven",
    "manufacturing": "invoice_driven",
}


def _to_resp(b: Business) -> BusinessResponse:
    return BusinessResponse(
        id=b.id,
        name=b.name,
        archetype=b.archetype,
        revenue_mode=b.revenue_mode,
        opening_balance_inr=float(b.opening_balance_inr),
        balance_as_of=b.balance_as_of,
        inflow_haircut=float(b.inflow_haircut),
        overdraft_limit_inr=float(b.overdraft_limit_inr),
        created_at=b.created_at,
    )


@router.post("", response_model=BusinessResponse, status_code=status.HTTP_201_CREATED)
def create_business(
    req: BusinessCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BusinessResponse:
    set_rls_context(db, user_id=current_user.id)
    rev_mode = req.revenue_mode or DEFAULT_REVENUE_MODE[req.archetype]
    biz = Business(
        owner_id=current_user.id,
        name=req.name.strip(),
        archetype=req.archetype,
        revenue_mode=rev_mode,
        opening_balance_inr=req.opening_balance_inr,
        balance_as_of=req.balance_as_of or date.today(),
        inflow_haircut=req.inflow_haircut,
        overdraft_limit_inr=req.overdraft_limit_inr,
    )
    db.add(biz)
    db.commit()
    db.refresh(biz)
    return _to_resp(biz)


@router.get("", response_model=list[BusinessResponse])
def list_businesses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[BusinessResponse]:
    set_rls_context(db, user_id=current_user.id)
    rows = db.query(Business).filter(Business.owner_id == current_user.id).order_by(Business.created_at.desc()).all()
    return [_to_resp(r) for r in rows]


@router.get("/{business_id}", response_model=BusinessResponse)
def get_business(biz: Business = Depends(get_owned_business)) -> BusinessResponse:
    return _to_resp(biz)


@router.patch("/{business_id}", response_model=BusinessResponse)
def update_business(
    req: BusinessUpdateRequest,
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> BusinessResponse:
    if req.opening_balance_inr is not None:
        biz.opening_balance_inr = req.opening_balance_inr
    if req.balance_as_of is not None:
        biz.balance_as_of = req.balance_as_of
    if req.inflow_haircut is not None:
        biz.inflow_haircut = req.inflow_haircut
    if req.overdraft_limit_inr is not None:
        biz.overdraft_limit_inr = req.overdraft_limit_inr
    if req.revenue_mode is not None:
        biz.revenue_mode = req.revenue_mode
    db.commit()
    db.refresh(biz)
    invalidate_dashboard_cache(biz.id)
    run_forecast_and_persist(db, biz)
    return _to_resp(biz)
