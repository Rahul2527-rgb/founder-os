"""Daily business notification bar, trend markers, downloadable report, and WhatsApp dispatch endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from ...core.security import get_current_user, get_owned_business
from ...db.models import Business, NotificationLog, User
from ...db.session import get_db
from ...schemas.api import (
    NotificationLogItem,
    NotificationPreferenceRequest,
    NotificationPreferenceResponse,
    NotificationsOverviewResponse,
    WhatsAppDispatchResponse,
)
from ...services.notifications import (
    build_report_document_html,
    build_wa_me_url,
    build_whatsapp_daily_report,
    compute_daily_trend_markers,
    dispatch_whatsapp_report,
    get_or_create_preference,
)

router = APIRouter(prefix="/businesses/{business_id}", tags=["notifications"])


@router.get("/notifications", response_model=NotificationsOverviewResponse)
def get_notifications_overview(
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationsOverviewResponse:
    """Return live daily trend markers, WhatsApp preferences, report preview, and notification logs."""
    _ = current_user
    pref = get_or_create_preference(db, biz)
    markers = compute_daily_trend_markers(db, biz)
    report_preview = build_whatsapp_daily_report(biz, markers, lang=pref.language)
    wa_url = build_wa_me_url(pref.whatsapp_number, report_preview)

    logs = (
        db.query(NotificationLog)
        .filter(NotificationLog.business_id == biz.id)
        .order_by(NotificationLog.created_at.desc())
        .limit(20)
        .all()
    )
    db.commit()

    unread_count = sum(1 for l in logs if l.delivery_status in ("unread", "ready_for_whatsapp"))
    return NotificationsOverviewResponse(
        business_id=biz.id,
        business_name=biz.name,
        unread_count=unread_count,
        preference=NotificationPreferenceResponse(
            business_id=biz.id,
            whatsapp_number=pref.whatsapp_number,
            daily_whatsapp_enabled=pref.daily_whatsapp_enabled,
            report_time_ist=pref.report_time_ist,
            language=pref.language,
            updated_at=pref.updated_at,
        ),
        trend_markers=markers,
        report_preview=report_preview,
        wa_me_url=wa_url,
        logs=[
            NotificationLogItem(
                id=l.id,
                channel=l.channel,
                title=l.title,
                summary_text=l.summary_text,
                trend_markers=dict(l.trend_markers or {}),
                delivery_status=l.delivery_status,
                created_at=l.created_at,
            )
            for l in logs
        ],
    )


@router.put("/notifications/preferences", response_model=NotificationPreferenceResponse)
def update_notification_preferences(
    req: NotificationPreferenceRequest,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationPreferenceResponse:
    """Save WhatsApp phone number, daily schedule time, and report language."""
    _ = current_user
    pref = get_or_create_preference(db, biz)
    pref.whatsapp_number = (req.whatsapp_number or "").strip()
    pref.daily_whatsapp_enabled = req.daily_whatsapp_enabled
    pref.report_time_ist = req.report_time_ist.strip() or "20:00"
    pref.language = req.language
    pref.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(pref)
    return NotificationPreferenceResponse(
        business_id=biz.id,
        whatsapp_number=pref.whatsapp_number,
        daily_whatsapp_enabled=pref.daily_whatsapp_enabled,
        report_time_ist=pref.report_time_ist,
        language=pref.language,
        updated_at=pref.updated_at,
    )


@router.post("/notifications/send-whatsapp", response_model=WhatsAppDispatchResponse)
def send_daily_whatsapp_now(
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WhatsAppDispatchResponse:
    """Generate today's day-to-night trend report and dispatch/log for WhatsApp."""
    _ = current_user
    pref = get_or_create_preference(db, biz)
    log, wa_url = dispatch_whatsapp_report(db, biz, pref)
    return WhatsAppDispatchResponse(
        log_id=log.id,
        delivery_status=log.delivery_status,
        report_text=log.summary_text,
        wa_me_url=wa_url,
        trend_markers=dict(log.trend_markers or {}),
    )


@router.post("/notifications/{log_id}/read")
def mark_notification_read(
    log_id: UUID,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    _ = current_user
    log = (
        db.query(NotificationLog)
        .filter(NotificationLog.id == log_id, NotificationLog.business_id == biz.id)
        .first()
    )
    if log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found")
    log.delivery_status = "read"
    db.commit()
    return {"status": "read"}


@router.get("/notifications/daily-report/document")
def download_daily_report_document(
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download a printable HTML daily trend report document for sharing or archiving."""
    _ = current_user
    pref = get_or_create_preference(db, biz)
    markers = compute_daily_trend_markers(db, biz)
    report_text = build_whatsapp_daily_report(biz, markers, lang=pref.language)
    doc = build_report_document_html(biz, markers, report_text)
    return Response(
        content=doc,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="founderos-daily-report.html"'},
    )
