"""Admin & Founder maintainable software release versioning and feature-flag endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...core.security import get_current_user
from ...db.models import AppRelease, User
from ...db.session import get_db
from ...schemas.api import (
    AppReleaseCreateRequest,
    AppReleaseResponse,
    AppReleaseUpdateRequest,
)

router = APIRouter(prefix="/releases", tags=["releases"])

DEFAULT_FLAGS = {
    "bilingual_voice": True,
    "daily_whatsapp_reports": True,
    "credit_referral_gate": True,
    "predictive_haircut_radar": True,
}


def _ensure_seed_releases(db: Session) -> None:
    if db.query(AppRelease).count() > 0:
        return
    now = datetime.now(timezone.utc)
    db.add(
        AppRelease(
            version="v1.0.0",
            title="Initial MSME Cash-Flow Cockpit",
            release_type="monthly",
            status="archived",
            changelog="Launched 56-day cash-flow forecast, Business Health Score, and DPDP consent ledger.",
            feature_flags=dict(DEFAULT_FLAGS),
            created_by="FounderOS Core",
            published_at=now,
        )
    )
    db.add(
        AppRelease(
            version="v1.1.0",
            title="Monthly Update: Bilingual AI Copilot & WhatsApp Daily Reports",
            release_type="monthly",
            status="published",
            changelog=(
                "• Added 3D obsidian glassmorphic UI across Sign-In, Dashboard, and Business Copilot.\n"
                "• Added bilingual Hindi/English voice notes with searchable named session history.\n"
                "• Added Daily Pulse Notification Bar with automated WhatsApp trend reports."
            ),
            feature_flags=dict(DEFAULT_FLAGS),
            created_by="Founder Admin",
            published_at=now,
        )
    )
    db.commit()


def _to_response(row: AppRelease) -> AppReleaseResponse:
    return AppReleaseResponse(
        id=row.id,
        version=row.version,
        title=row.title,
        release_type=row.release_type,
        status=row.status,
        changelog=row.changelog,
        feature_flags=dict(row.feature_flags or {}),
        created_by=row.created_by,
        published_at=row.published_at,
    )


@router.get("/latest", response_model=AppReleaseResponse)
def get_latest_release(db: Session = Depends(get_db)) -> AppReleaseResponse:
    """Return the currently active published software release and feature flags."""
    _ensure_seed_releases(db)
    row = (
        db.query(AppRelease)
        .filter(AppRelease.status == "published")
        .order_by(AppRelease.published_at.desc())
        .first()
    )
    if row is None:
        row = db.query(AppRelease).order_by(AppRelease.published_at.desc()).first()
    assert row is not None
    return _to_response(row)


@router.get("", response_model=list[AppReleaseResponse])
def list_releases(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AppReleaseResponse]:
    """List all monthly, market-update, and hotfix releases newest-first."""
    _ = current_user
    _ensure_seed_releases(db)
    rows = db.query(AppRelease).order_by(AppRelease.published_at.desc()).all()
    return [_to_response(r) for r in rows]


@router.post("", response_model=AppReleaseResponse, status_code=status.HTTP_201_CREATED)
def create_release(
    req: AppReleaseCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AppReleaseResponse:
    """Publish or stage a new maintainable software update (monthly, market_update, or hotfix)."""
    _ensure_seed_releases(db)
    existing = db.query(AppRelease).filter(AppRelease.version == req.version.strip()).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Release version {req.version.strip()} already exists.",
        )

    if req.status == "published":
        db.query(AppRelease).filter(AppRelease.status == "published").update(
            {"status": "archived"}, synchronize_session=False
        )

    row = AppRelease(
        version=req.version.strip(),
        title=req.title.strip(),
        release_type=req.release_type,
        status=req.status,
        changelog=req.changelog.strip(),
        feature_flags=req.feature_flags or dict(DEFAULT_FLAGS),
        created_by=current_user.full_name or current_user.email,
        published_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_response(row)


@router.patch("/{release_id}", response_model=AppReleaseResponse)
def update_release(
    release_id: UUID,
    req: AppReleaseUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AppReleaseResponse:
    """Promote a staged release to published, archive it, or update feature flags."""
    _ = current_user
    row = db.query(AppRelease).filter(AppRelease.id == release_id).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release not found")

    if req.status == "published":
        db.query(AppRelease).filter(AppRelease.id != row.id, AppRelease.status == "published").update(
            {"status": "archived"}, synchronize_session=False
        )
        row.published_at = datetime.now(timezone.utc)
    if req.status is not None:
        row.status = req.status
    if req.changelog is not None:
        row.changelog = req.changelog.strip()
    if req.feature_flags is not None:
        row.feature_flags = req.feature_flags

    db.commit()
    db.refresh(row)
    return _to_response(row)
