"""Separated Celery tasks for IO ingestion (io_queue) and ML forecasting (ml_queue)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from ..adapters.aa_adapter import AASandboxAdapter
from ..core.redis_client import get_cache
from ..db.models import Business, NotificationPreference
from ..db.session import system_db_session
from ..services.ingestion import ingest_financial_events
from ..services.notifications import dispatch_whatsapp_report
from ..services.pipeline import invalidate_dashboard_cache, run_forecast_and_persist
from .celery_app import celery_app


@celery_app.task(name="founderos.tasks.run_forecast_pipeline")
def run_forecast_pipeline_task(business_id: str, job_id: str) -> dict[str, str]:
    cache = get_cache()
    cache.set_json(f"fos:job:{job_id}", {"job_id": job_id, "status": "running", "queue": "ml_queue"}, ttl_seconds=3600)
    try:
        with system_db_session() as db:
            biz = db.query(Business).filter(Business.id == UUID(business_id)).first()
            if biz is None:
                cache.set_json(
                    f"fos:job:{job_id}",
                    {"job_id": job_id, "status": "failed", "error": "Business not found"},
                    ttl_seconds=3600,
                )
                return {"status": "failed"}
            fc = run_forecast_and_persist(db, biz)
            cache.set_json(
                f"fos:job:{job_id}",
                {"job_id": job_id, "status": "completed", "forecast_run_id": str(fc.id), "queue": "ml_queue"},
                ttl_seconds=3600,
            )
            return {"status": "completed", "forecast_run_id": str(fc.id)}
    except Exception as exc:
        cache.set_json(
            f"fos:job:{job_id}",
            {"job_id": job_id, "status": "failed", "error": str(exc), "queue": "ml_queue"},
            ttl_seconds=3600,
        )
        raise


@celery_app.task(name="founderos.tasks.aa_sandbox_sync")
def aa_sandbox_sync_task(business_id: str, consent_handle: str, job_id: str) -> dict[str, object]:
    cache = get_cache()
    cache.set_json(f"fos:job:{job_id}", {"job_id": job_id, "status": "running", "queue": "io_queue"}, ttl_seconds=3600)
    with system_db_session() as db:
        biz = db.query(Business).filter(Business.id == UUID(business_id)).first()
        if biz is None:
            cache.set_json(
                f"fos:job:{job_id}",
                {"job_id": job_id, "status": "failed", "error": "Business not found"},
                ttl_seconds=3600,
            )
            return {"status": "failed"}
        adapter = AASandboxAdapter()
        events = adapter.fetch_financial_events(consent_handle, biz.balance_as_of or date.today(), days=90)
        res = ingest_financial_events(db, biz, events, source_type="aa_sandbox", idempotency_key=f"aa:{consent_handle}")
        invalidate_dashboard_cache(biz.id)
        cache.set_json(
            f"fos:job:{job_id}",
            {"job_id": job_id, "status": "completed", "inserted": res.inserted, "queue": "io_queue"},
            ttl_seconds=3600,
        )
        return {"status": "completed", "inserted": res.inserted}


@celery_app.task(name="founderos.tasks.dispatch_daily_whatsapp_reports")
def dispatch_daily_whatsapp_reports_task() -> dict[str, int]:
    """Automated daily day-to-night WhatsApp business report dispatcher."""
    dispatched = 0
    with system_db_session() as db:
        prefs = (
            db.query(NotificationPreference)
            .filter(NotificationPreference.daily_whatsapp_enabled.is_(True))
            .all()
        )
        for pref in prefs:
            biz = db.query(Business).filter(Business.id == pref.business_id).first()
            if biz is None:
                continue
            dispatch_whatsapp_report(db, biz, pref)
            dispatched += 1
    return {"dispatched": dispatched}
