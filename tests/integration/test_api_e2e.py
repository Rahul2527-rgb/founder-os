"""End-to-end API integration tests covering Auth, IDOR, DPDP, Idempotency, Celery routes, Chat, and Referrals."""

from datetime import date, timedelta
import os

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Force eager Celery & isolated SQLite DB before importing backend modules
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from backend.src.core.redis_client import reset_cache_for_tests
from backend.src.db import session as db_session_mod
from backend.src.db.models import StatutoryAuditLedger
from backend.src.db.session import Base, get_db
from backend.src.main import app
from backend.src.worker.celery_app import celery_app


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_founderos.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    reset_cache_for_tests()
    orig_session_local = db_session_mod.SessionLocal
    db_session_mod.SessionLocal = TestingSession

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc, TestingSession
    app.dependency_overrides.clear()
    db_session_mod.SessionLocal = orig_session_local


def _register_and_create_biz(tc: TestClient, email: str, name: str = "My Retail Shop"):
    r = tc.post("/api/v1/auth/register", json={"email": email, "password": "StrongPass123", "full_name": "Owner"})
    assert r.status_code == 201
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    b = tc.post(
        "/api/v1/businesses",
        json={"name": name, "archetype": "retail", "opening_balance_inr": 80000, "inflow_haircut": 0.10},
        headers=headers,
    )
    assert b.status_code == 201
    return headers, b.json()["id"]


def test_celery_queues_are_physically_separated():
    routes = celery_app.conf.task_routes
    assert routes["founderos.tasks.aa_sandbox_sync"]["queue"] == "io_queue"
    assert routes["founderos.tasks.run_forecast_pipeline"]["queue"] == "ml_queue"


def test_idor_protection_blocks_cross_tenant_access(client):
    tc, _ = client
    h_a, biz_a = _register_and_create_biz(tc, "owner_a@example.com", "Shop A")
    h_b, _ = _register_and_create_biz(tc, "owner_b@example.com", "Shop B")

    assert tc.get(f"/api/v1/businesses/{biz_a}", headers=h_a).status_code == 200
    assert tc.get(f"/api/v1/businesses/{biz_a}", headers=h_b).status_code == 404
    assert tc.get(f"/api/v1/businesses/{biz_a}/dashboard", headers=h_b).status_code == 404


def test_consent_gate_csv_idempotency_and_dpdp_erasure_decoupling(client):
    tc, TestingSession = client
    headers, biz_id = _register_and_create_biz(tc, "dpdp@example.com", "Kiran Store")

    csv_payload = (
        "date,direction,amount_inr,category,counterparty\n"
        "2026-10-01,inflow,25000,sales_receipt,UPI\n"
        "2026-10-01,outflow,15000,rent,Landlord\n"
        "2026-10-02,inflow,-500,sales_receipt,BadRow\n"
    ).encode("utf-8")

    # 1. Ingestion blocked without active DPDP consent
    denied = tc.post(
        f"/api/v1/businesses/{biz_id}/ingest/transactions",
        files={"file": ("tx.csv", csv_payload, "text/csv")},
        headers=headers,
    )
    assert denied.status_code == 403

    # 2. Grant consent
    c_res = tc.post(
        f"/api/v1/businesses/{biz_id}/consent",
        json={"source_type": "csv_upload", "purpose": "cashflow_forecasting"},
        headers=headers,
    )
    assert c_res.status_code == 201

    # 3. Upload CSV (2 valid, 1 rejected)
    up1 = tc.post(
        f"/api/v1/businesses/{biz_id}/ingest/transactions",
        files={"file": ("tx.csv", csv_payload, "text/csv")},
        headers={**headers, "Idempotency-Key": "batch-001"},
    )
    assert up1.status_code == 200
    assert up1.json()["inserted"] == 2
    assert up1.json()["rejected"] == 1
    assert up1.json()["idempotent_replay"] is False

    # 4. Replay exact same batch -> idempotent replay
    up2 = tc.post(
        f"/api/v1/businesses/{biz_id}/ingest/transactions",
        files={"file": ("tx.csv", csv_payload, "text/csv")},
        headers={**headers, "Idempotency-Key": "batch-001"},
    )
    assert up2.status_code == 200
    assert up2.json()["idempotent_replay"] is True

    # 5. Dashboard & Chat
    dash = tc.get(f"/api/v1/businesses/{biz_id}/dashboard", headers=headers)
    assert dash.status_code == 200
    assert len(dash.json()["daily_series"]) == 56

    chat_bad = tc.post(
        f"/api/v1/businesses/{biz_id}/chat",
        json={"message": "Which Bitcoin or stock should I buy?"},
        headers=headers,
    )
    assert chat_bad.status_code == 200
    assert chat_bad.json()["guardrail_status"] == "refused"

    # 5b. Voice Note chat endpoint (transcript + fallback audio-only)
    voice_res = tc.post(
        f"/api/v1/businesses/{biz_id}/chat/voice",
        files={"audio": ("voice_note.webm", b"RIFF-fake-audio-bytes", "audio/webm")},
        data={"transcript": "What is my Business Health Score?"},
        headers=headers,
    )
    assert voice_res.status_code == 200
    assert voice_res.json()["guardrail_status"] in ("passed", "fallback")

    voice_no_stt = tc.post(
        f"/api/v1/businesses/{biz_id}/chat/voice",
        files={"audio": ("voice_note.webm", b"RIFF-fake-audio-bytes", "audio/webm")},
        headers=headers,
    )
    assert voice_no_stt.status_code == 200
    assert voice_no_stt.json()["guardrail_status"] == "fallback"
    assert "could not detect clear speech" in voice_no_stt.json()["answer"].lower()

    # 5b. Named chat sessions, search, history persistence & clear
    sessions_res = tc.get(f"/api/v1/businesses/{biz_id}/chat/sessions", headers=headers)
    assert sessions_res.status_code == 200
    assert sessions_res.json()["total_count"] >= 1
    first_session = sessions_res.json()["sessions"][0]
    assert first_session["purpose"]

    search_res = tc.get(f"/api/v1/businesses/{biz_id}/chat/sessions?q=Health", headers=headers)
    assert search_res.status_code == 200
    assert search_res.json()["total_count"] >= 1

    hist = tc.get(
        f"/api/v1/businesses/{biz_id}/chat/history?session_id={first_session['id']}",
        headers=headers,
    )
    assert hist.status_code == 200
    assert hist.json()["total_count"] >= 2

    cleared = tc.delete(f"/api/v1/businesses/{biz_id}/chat/history", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["status"] == "cleared"
    hist_after = tc.get(f"/api/v1/businesses/{biz_id}/chat/history", headers=headers)
    assert hist_after.status_code == 200
    assert hist_after.json()["total_count"] == 0

    # 5c. Daily notification bar, trend markers, WhatsApp dispatch & downloadable report
    notif = tc.get(f"/api/v1/businesses/{biz_id}/notifications", headers=headers)
    assert notif.status_code == 200
    assert "day_net_inr" in notif.json()["trend_markers"]

    pref = tc.put(
        f"/api/v1/businesses/{biz_id}/notifications/preferences",
        json={"whatsapp_number": "+919876543210", "daily_whatsapp_enabled": True, "report_time_ist": "20:00", "language": "en"},
        headers=headers,
    )
    assert pref.status_code == 200
    assert pref.json()["whatsapp_number"] == "+919876543210"

    disp = tc.post(f"/api/v1/businesses/{biz_id}/notifications/send-whatsapp", headers=headers)
    assert disp.status_code == 200
    assert "wa.me/919876543210" in disp.json()["wa_me_url"]

    doc = tc.get(f"/api/v1/businesses/{biz_id}/notifications/daily-report/document", headers=headers)
    assert doc.status_code == 200
    assert "FounderOS Daily Trend" in doc.text

    # 5d. Admin & Founder maintainable releases
    lat = tc.get("/api/v1/releases/latest")
    assert lat.status_code == 200
    assert lat.json()["version"] == "v1.1.0"

    staged = tc.post(
        "/api/v1/releases",
        json={
            "version": "v1.2.0",
            "title": "December Monthly Update",
            "release_type": "monthly",
            "status": "staged",
            "changelog": "Added automated GST reminder templates.",
            "feature_flags": {"bilingual_voice": True, "daily_whatsapp_reports": True},
        },
        headers=headers,
    )
    assert staged.status_code == 201
    prom = tc.patch(f"/api/v1/releases/{staged.json()['id']}", json={"status": "published"}, headers=headers)
    assert prom.status_code == 200
    assert tc.get("/api/v1/releases/latest").json()["version"] == "v1.2.0"

    # 6. DPDP Hard Erasure preserves decoupled StatutoryAuditLedger!
    erase = tc.delete(f"/api/v1/businesses/{biz_id}/data", headers=headers)
    assert erase.status_code == 200
    assert erase.json()["deleted_counts"]["cash_transactions"] == 2

    with TestingSession() as db:
        audit_rows = db.query(StatutoryAuditLedger).all()
        event_types = {r.event_type for r in audit_rows}
        assert "consent_granted" in event_types
        assert "dpdp_hard_erasure" in event_types


def test_sample_service_invoiced_and_referral_gate(client):
    tc, _ = client
    headers, biz_id = _register_and_create_biz(tc, "svc@example.com", "Apex Tech Agency")

    tc.post(
        f"/api/v1/businesses/{biz_id}/consent",
        json={"source_type": "sample", "purpose": "cashflow_forecasting"},
        headers=headers,
    )
    smp = tc.post(f"/api/v1/businesses/{biz_id}/ingest/sample", json={"preset": "service_invoiced"}, headers=headers)
    assert smp.status_code == 200
    assert smp.json()["inserted"] > 50

    dash = tc.get(f"/api/v1/businesses/{biz_id}/dashboard", headers=headers).json()
    assert dash["business"]["revenue_mode"] == "invoice_driven"
    assert len(dash["actions"]) >= 1

    # Verify both AA Sandbox sync (StandardFinancialEvent) and Referral Opt-In paths explicitly
    aa_sync = tc.post(f"/api/v1/businesses/{biz_id}/aa/sandbox-sync", headers=headers)
    assert aa_sync.status_code == 200
    assert aa_sync.json()["status"] == "queued"

    # Explicit test of INELIGIBLE referral -> 422
    ref_consent = tc.post(
        f"/api/v1/businesses/{biz_id}/consent",
        json={"source_type": "partner_fiu_aa", "purpose": "lending_referral"},
        headers=headers,
    ).json()

    # Force low balance to trigger shortfall & score < 60 -> must fail referral gate with 422
    tc.patch(f"/api/v1/businesses/{biz_id}", json={"opening_balance_inr": 1000.0}, headers=headers)
    elig_bad = tc.get(f"/api/v1/businesses/{biz_id}/referral/eligibility", headers=headers).json()
    assert elig_bad["eligible"] is False
    opt_bad = tc.post(
        f"/api/v1/businesses/{biz_id}/referral/opt-in",
        json={"consent_id": ref_consent["id"], "owner_confirmed": True},
        headers=headers,
    )
    assert opt_bad.status_code == 422

    # Boost balance to strong runway (no shortfall, score >= 60) -> must pass & return APR-sorted KFS offers
    tc.patch(f"/api/v1/businesses/{biz_id}", json={"opening_balance_inr": 2_500_000.0}, headers=headers)
    elig_good = tc.get(f"/api/v1/businesses/{biz_id}/referral/eligibility", headers=headers).json()
    assert elig_good["eligible"] is True
    opt_good = tc.post(
        f"/api/v1/businesses/{biz_id}/referral/opt-in",
        json={"consent_id": ref_consent["id"], "owner_confirmed": True},
        headers=headers,
    )
    assert opt_good.status_code == 200
    offers = opt_good.json()["offers"]
    assert len(offers) >= 2
    assert offers[0]["apr_pct"] <= offers[1]["apr_pct"]
    assert "cooling_off_period_days" in offers[0]["kfs_payload"]
