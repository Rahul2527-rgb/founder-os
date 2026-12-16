"""Standalone deployment smoke-verification script for a running FounderOS API."""

from __future__ import annotations

import argparse
import sys
import uuid
import httpx


def run_smoke(base_url: str) -> None:
    base = base_url.rstrip("/")
    with httpx.Client(timeout=30.0, trust_env=False) as client:
        h = client.get(f"{base}/health")
        h.raise_for_status()
        r = client.get(f"{base}/ready")
        r.raise_for_status()
        print("Health & Ready OK:", r.json())

        email = f"smoke-{uuid.uuid4().hex[:8]}@founderos.local"
        reg = client.post(
            f"{base}/api/v1/auth/register",
            json={"email": email, "password": "SmokePassword123", "full_name": "Smoke Tester"},
        )
        reg.raise_for_status()
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        biz = client.post(
            f"{base}/api/v1/businesses",
            json={"name": "Smoke Retail", "archetype": "retail", "opening_balance_inr": 79752},
            headers=headers,
        )
        biz.raise_for_status()
        biz_id = biz.json()["id"]

        c = client.post(
            f"{base}/api/v1/businesses/{biz_id}/consent",
            json={"source_type": "sample", "purpose": "cashflow_forecasting"},
            headers=headers,
        )
        c.raise_for_status()

        smp = client.post(
            f"{base}/api/v1/businesses/{biz_id}/ingest/sample",
            json={"preset": "retail_daily"},
            headers=headers,
        )
        smp.raise_for_status()

        dash = client.get(f"{base}/api/v1/businesses/{biz_id}/dashboard", headers=headers)
        dash.raise_for_status()
        data = dash.json()
        assert len(data["daily_series"]) == 56
        assert len(data["actions"]) >= 1
        print(f"Dashboard OK: score={data['health_score']} band={data['health_band']} actions={len(data['actions'])}")

        erase = client.delete(f"{base}/api/v1/businesses/{biz_id}/data", headers=headers)
        erase.raise_for_status()
        print("DPDP Erasure OK:", erase.json()["erasure_receipt_id"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8000")
    args = parser.parse_args()
    try:
        run_smoke(args.base_url)
    except Exception as exc:
        print("SMOKE CHECK FAILED:", exc, file=sys.stderr)
        sys.exit(1)
