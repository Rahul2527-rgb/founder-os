"""Unit tests for ml_engine: cold-start, zero-div, NaN safety, receivables, haircut, actions."""

from datetime import date, timedelta
import json
import math
import random

from ml_engine import (
    compute_business_health_score,
    compute_counterparty_delays,
    generate_ranked_actions,
    project_open_receivables,
    run_cashflow_forecast,
)
from ml_engine.contracts import DailyCashPoint, InvoiceRecord, sanitize_json_numbers


def test_zero_data_cold_start_and_no_nan():
    as_of = date(2026, 11, 25)
    fc = run_cashflow_forecast(
        daily_points=[],
        invoices=[],
        as_of_date=as_of,
        opening_balance_inr=50000.0,
        revenue_mode="daily_cash",
        prefer_prophet=False,
    )
    hs = compute_business_health_score([], as_of, 50000.0)

    assert fc.model_tier == "cold_start_rules"
    assert fc.confidence_tier == "low"
    assert len(fc.daily_series) == 56
    assert math.isfinite(fc.lowest_balance_inr)
    assert hs.is_partial is True
    assert hs.data_coverage_days == 0
    assert math.isfinite(hs.score)

    # Strict JSON check: sanitize_json_numbers ensures zero NaN/Inf
    payload = sanitize_json_numbers({"score": hs.score, "nan_val": float("nan"), "inf_val": float("inf")})
    serialized = json.dumps(payload, allow_nan=False)
    assert '"nan_val": null' in serialized


def test_zero_outflow_and_zero_inflow_division_safety():
    as_of = date(2026, 11, 25)
    pts = [DailyCashPoint(day=as_of - timedelta(days=i), inflow_inr=0.0, outflow_inr=0.0) for i in range(40)]
    hs = compute_business_health_score(pts, as_of, 25000.0)
    assert math.isfinite(hs.score)
    assert hs.raw_metrics["runway_days"] == 45.0
    assert hs.components["runway"] == 1.0


def test_receivables_delay_and_no_double_counting():
    as_of = date(2026, 11, 25)
    invoices = [
        InvoiceRecord(
            invoice_number="INV-1",
            direction="receivable",
            counterparty_name="Apex Retail",
            issue_date=as_of - timedelta(days=50),
            due_date=as_of - timedelta(days=20),
            amount_inr=100000.0,
            paid_amount_inr=100000.0,
            paid_date=as_of - timedelta(days=10),
            status="paid",
        ),
        InvoiceRecord(
            invoice_number="INV-2",
            direction="receivable",
            counterparty_name="Apex Retail",
            issue_date=as_of - timedelta(days=25),
            due_date=as_of - timedelta(days=5),
            amount_inr=120000.0,
            paid_amount_inr=0.0,
            status="overdue",
        ),
    ]
    delays = compute_counterparty_delays(invoices)
    assert delays["apex retail"] == 10

    sched, overdue = project_open_receivables(invoices, as_of, horizon_days=56)
    assert len(overdue) == 1
    assert overdue[0].days_overdue == 5
    assert sum(sched.values()) == 120000.0 * 0.75

    # In invoice_driven mode, Days 1-30 inflows must equal scheduled receivables (no tx double-count)
    pts = [DailyCashPoint(day=as_of - timedelta(days=i), inflow_inr=20000.0, outflow_inr=10000.0) for i in range(60)]
    fc = run_cashflow_forecast(
        daily_points=pts,
        invoices=invoices,
        as_of_date=as_of,
        opening_balance_inr=50000.0,
        revenue_mode="invoice_driven",
        prefer_prophet=False,
    )
    first_30_inflow = sum(d.forecast_inflow_inr for d in fc.daily_series[:30])
    assert abs(first_30_inflow - 90000.0) < 1e-2


def test_haircut_monotonicity_and_snaive_364d_signal():
    as_of = date(2026, 11, 25)
    rng = random.Random(42)
    pts = [
        DailyCashPoint(
            day=as_of - timedelta(days=400 - i),
            inflow_inr=round(20000.0 * rng.uniform(0.8, 1.2), 2),
            outflow_inr=24000.0 if (as_of - timedelta(days=400 - i)).day in (1, 5) else 15000.0,
        )
        for i in range(401)
    ]

    fc0 = run_cashflow_forecast(pts, [], as_of, 40000.0, "daily_cash", inflow_haircut=0.0, prefer_prophet=False)
    fc20 = run_cashflow_forecast(pts, [], as_of, 40000.0, "daily_cash", inflow_haircut=0.20, prefer_prophet=False)

    assert fc0.snaive_risk_flag is not None
    assert fc20.lowest_balance_inr <= fc0.lowest_balance_inr
    assert fc20.total_forecast_inflow_inr < fc0.total_forecast_inflow_inr


def test_ranked_actions_prioritize_overdue_and_shortfall():
    as_of = date(2026, 11, 25)
    pts = [DailyCashPoint(day=as_of - timedelta(days=i), inflow_inr=12000.0, outflow_inr=18000.0) for i in range(90)]
    invoices = [
        InvoiceRecord(
            invoice_number="INV-99",
            direction="receivable",
            counterparty_name="Metro Client",
            issue_date=as_of - timedelta(days=40),
            due_date=as_of - timedelta(days=12),
            amount_inr=150000.0,
            status="overdue",
        )
    ]
    fc = run_cashflow_forecast(pts, invoices, as_of, 30000.0, "daily_cash", 0.10, prefer_prophet=False)
    hs = compute_business_health_score(pts, as_of, 30000.0)
    actions, _ = generate_ranked_actions(fc, hs, pts, invoices)

    assert len(actions) >= 1
    assert actions[0].category == "collect_receivable"
    assert "Metro Client" in actions[0].action_title
    # Working capital option must NOT be suggested when shortfall exists / score < 60
    assert all(a.category != "working_capital_option" for a in actions)
