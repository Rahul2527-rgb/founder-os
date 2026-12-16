"""Forecast execution (ml_queue), dashboard retrieval, and action status endpoints."""

from __future__ import annotations

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...core.redis_client import get_cache
from ...core.security import get_owned_business
from ...db.models import ActionRecommendation, Business
from ...db.session import get_db
from ...schemas.api import ActionStatusUpdateRequest, DashboardResponse
from ...services.pipeline import get_dashboard_response, invalidate_dashboard_cache
from ...worker.tasks import run_forecast_pipeline_task

router = APIRouter(prefix="/businesses/{business_id}", tags=["forecast-dashboard"])


@router.post("/forecast/run")
def trigger_forecast(
    biz: Business = Depends(get_owned_business),
) -> dict[str, str]:
    job_id = str(uuid4())
    get_cache().set_json(f"fos:job:{job_id}", {"job_id": job_id, "status": "queued", "queue": "ml_queue"})
    run_forecast_pipeline_task.apply_async(args=[str(biz.id), job_id], queue="ml_queue")
    return {"job_id": job_id, "status": "queued", "queue": "ml_queue"}


@router.get("/jobs/{job_id}")
def get_job_status(
    job_id: str,
    biz: Business = Depends(get_owned_business),
) -> dict[str, object]:
    data = get_cache().get_json(f"fos:job:{job_id}")
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return data


@router.get("/dashboard", response_model=DashboardResponse)
def get_dashboard(
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> DashboardResponse:
    return get_dashboard_response(db, biz)


@router.patch("/actions/{action_id}")
def update_action_status(
    action_id: UUID,
    req: ActionStatusUpdateRequest,
    biz: Business = Depends(get_owned_business),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    act = (
        db.query(ActionRecommendation)
        .filter(ActionRecommendation.id == action_id, ActionRecommendation.business_id == biz.id)
        .first()
    )
    if act is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Action not found")
    act.status = req.status
    db.commit()
    invalidate_dashboard_cache(biz.id)
    return {"id": str(act.id), "status": act.status}
