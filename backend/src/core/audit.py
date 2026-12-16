"""Decoupled statutory compliance ledger writer (PII-free cryptographic hashes)."""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import hmac
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from ..config import get_settings
from ..db.models import StatutoryAuditLedger


def hash_identifier(value: UUID | str) -> str:
    secret = get_settings().audit_hmac_secret.encode("utf-8")
    return hmac.new(secret, str(value).encode("utf-8"), hashlib.sha256).hexdigest()


def record_statutory_event(
    db: Session,
    business_id: UUID,
    actor_id: UUID,
    regulation_scope: str,
    event_type: str,
    payload: dict[str, Any],
    retention_years: int = 8,
) -> StatutoryAuditLedger:
    """Persist PII-free compliance proof independent of operational tenant tables."""
    entry = StatutoryAuditLedger(
        tenant_ref_hash=hash_identifier(business_id),
        actor_ref_hash=hash_identifier(actor_id),
        regulation_scope=regulation_scope,
        event_type=event_type,
        retention_until=date.today() + timedelta(days=365 * retention_years),
        payload=payload,
    )
    db.add(entry)
    return entry
