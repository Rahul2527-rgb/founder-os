"""Orchestration service connecting Postgres ledger/invoices -> ml_engine -> Redis cache."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from ml_engine import (
    build_signal_summary,
    compute_business_health_score,
    explain_action_or_summary,
    generate_ranked_actions,
    run_cashflow_forecast,
)
from ml_engine.contracts import DailyCashPoint, InvoiceRecord, sanitize_json_numbers

from ..core.redis_client import get_cache
from ..db.models import (
    ActionRecommendation,
    Business,
    CashTransaction,
    ForecastRun,
    HealthScoreSnapshot,
    Invoice,
)
from ..schemas.api import (
    ActionResponse,
    BusinessResponse,
    DashboardResponse,
    ForecastDayResponse,
)

DASHBOARD_DISCLAIMER = (
    "Early warning only — not a financial guarantee or credit decision. "
    "Forecasts are most reliable over the next 21 days."
)


def dashboard_cache_key(business_id: UUID) -> str:
    return f"fos:dash:{business_id}"


def invalidate_dashboard_cache(business_id: UUID) -> None:
    get_cache().delete(dashboard_cache_key(business_id))


def run_forecast_and_persist(db: Session, business: Business, prefer_prophet: bool = True) -> ForecastRun:
    """Execute deterministic forecast, health score, action ranking, and grounded explanations."""
    tx_rows = (
        db.query(CashTransaction)
        .filter(CashTransaction.business_id == business.id)
        .order_by(CashTransaction.tx_date.asc())
        .all()
    )
    inv_rows = db.query(Invoice).filter(Invoice.business_id == business.id).all()

    by_day: dict[date, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for tx in tx_rows:
        if tx.direction == "inflow":
            by_day[tx.tx_date][0] += float(tx.amount_inr)
        else:
            by_day[tx.tx_date][1] += float(tx.amount_inr)

    daily_points = [
        DailyCashPoint(day=dt, inflow_inr=vals[0], outflow_inr=vals[1])
        for dt, vals in sorted(by_day.items(), key=lambda x: x[0])
    ]
    invoices = [
        InvoiceRecord(
            invoice_number=inv.invoice_number,
            direction=inv.direction,
            counterparty_name=inv.counterparty_name,
            issue_date=inv.issue_date,
            due_date=inv.due_date,
            amount_inr=float(inv.amount_inr),
            paid_amount_inr=float(inv.paid_amount_inr),
            paid_date=inv.paid_date,
            status=inv.status,
        )
        for inv in inv_rows
    ]

    as_of = business.balance_as_of or date.today()
    fc = run_cashflow_forecast(
        daily_points=daily_points,
        invoices=invoices,
        as_of_date=as_of,
        opening_balance_inr=float(business.opening_balance_inr),
        revenue_mode=business.revenue_mode,
        inflow_haircut=float(business.inflow_haircut),
        horizon_days=56,
        overdraft_limit_inr=float(business.overdraft_limit_inr),
        prefer_prophet=prefer_prophet,
    )
    hs = compute_business_health_score(
        daily_points=daily_points,
        as_of_date=as_of,
        opening_balance_inr=float(business.opening_balance_inr),
    )
    actions, overdue_list = generate_ranked_actions(fc, hs, daily_points, invoices)
    payload = build_signal_summary(
        business_name=business.name,
        archetype=business.archetype,
        revenue_mode=business.revenue_mode,
        forecast=fc,
        health=hs,
        actions=actions,
        overdue_list=overdue_list,
    )

    series_json = sanitize_json_numbers(
        [
            {
                "date": p.day.isoformat(),
                "day_index": p.day_index,
                "p10_balance_inr": p.p10_balance_inr,
                "base_balance_inr": p.base_balance_inr,
                "p90_balance_inr": p.p90_balance_inr,
                "forecast_inflow_inr": p.forecast_inflow_inr,
                "forecast_outflow_inr": p.forecast_outflow_inr,
                "receivable_inflow_inr": p.receivable_inflow_inr,
                "payable_outflow_inr": p.payable_outflow_inr,
            }
            for p in fc.daily_series
        ]
    )

    fc_row = ForecastRun(
        business_id=business.id,
        as_of_date=fc.as_of_date,
        horizon_days=fc.horizon_days,
        model_tier=fc.model_tier,
        haircut_applied=fc.haircut_applied,
        opening_balance_inr=fc.opening_balance_inr,
        data_coverage_days=fc.data_coverage_days,
        confidence_tier=fc.confidence_tier,
        first_shortfall_day=fc.first_shortfall_day,
        first_shortfall_date=fc.first_shortfall_date,
        lowest_balance_inr=fc.lowest_balance_inr,
        lowest_balance_date=fc.lowest_balance_date,
        snaive_risk_flag=fc.snaive_risk_flag,
        daily_series=series_json,
    )
    db.add(fc_row)
    db.flush()

    hs_row = HealthScoreSnapshot(
        business_id=business.id,
        forecast_run_id=fc_row.id,
        as_of_date=hs.as_of_date,
        score=hs.score,
        band=hs.band,
        band_label=hs.band_label,
        lowest_component=hs.lowest_component,
        components=sanitize_json_numbers(hs.components),
        raw_metrics=sanitize_json_numbers({**hs.raw_metrics, "lowest_component_reason": hs.lowest_component_reason}),
        data_coverage_days=hs.data_coverage_days,
        is_partial=hs.is_partial,
    )
    db.add(hs_row)

    for act in actions:
        # Narrate top action with LLM if configured (strict unit & numeric parity checked), else deterministic
        if act.rank == 1:
            explained = explain_action_or_summary(
                payload,
                question=f"Explain why this priority action matters: {act.action_title}. {act.why_summary}",
            )
            expl_text = explained.text
            expl_src = explained.source
        else:
            expl_text = act.deterministic_explanation
            expl_src = "deterministic_template"

        db.add(
            ActionRecommendation(
                business_id=business.id,
                forecast_run_id=fc_row.id,
                rank=act.rank,
                urgency=act.urgency,
                category=act.category,
                impact_inr=act.impact_inr,
                target_date=act.target_date,
                action_title=act.action_title,
                why_summary=act.why_summary,
                structured_payload=sanitize_json_numbers(act.structured_payload),
                grounded_explanation=expl_text,
                explanation_source=expl_src,
                status="open",
            )
        )

    db.commit()
    db.refresh(fc_row)
    invalidate_dashboard_cache(business.id)
    return fc_row


def get_dashboard_response(db: Session, business: Business) -> DashboardResponse:
    """Serve non-blocking DashboardResponse from Redis cache or latest persisted run."""
    cache = get_cache()
    c_key = dashboard_cache_key(business.id)
    cached = cache.get_json(c_key)
    if cached is not None:
        return DashboardResponse.model_validate(cached)

    fc_row = (
        db.query(ForecastRun)
        .filter(ForecastRun.business_id == business.id)
        .order_by(ForecastRun.created_at.desc())
        .first()
    )
    if fc_row is None:
        fc_row = run_forecast_and_persist(db, business)

    hs_row = (
        db.query(HealthScoreSnapshot)
        .filter(HealthScoreSnapshot.forecast_run_id == fc_row.id)
        .first()
    )
    act_rows = (
        db.query(ActionRecommendation)
        .filter(ActionRecommendation.forecast_run_id == fc_row.id)
        .order_by(ActionRecommendation.rank.asc())
        .all()
    )

    raw_metrics_clean = {
        k: v for k, v in (hs_row.raw_metrics or {}).items() if k != "lowest_component_reason"
    }
    lowest_reason = (hs_row.raw_metrics or {}).get("lowest_component_reason", "")

    resp = DashboardResponse(
        business=BusinessResponse(
            id=business.id,
            name=business.name,
            archetype=business.archetype,
            revenue_mode=business.revenue_mode,
            opening_balance_inr=float(business.opening_balance_inr),
            balance_as_of=business.balance_as_of,
            inflow_haircut=float(business.inflow_haircut),
            overdraft_limit_inr=float(business.overdraft_limit_inr),
            created_at=business.created_at,
        ),
        as_of_date=fc_row.as_of_date,
        model_tier=fc_row.model_tier,
        confidence_tier=fc_row.confidence_tier,
        high_confidence_window_days=21,
        data_coverage_days=fc_row.data_coverage_days,
        haircut_applied=float(fc_row.haircut_applied),
        first_shortfall_day=fc_row.first_shortfall_day,
        first_shortfall_date=fc_row.first_shortfall_date,
        lowest_balance_inr=float(fc_row.lowest_balance_inr),
        lowest_balance_date=fc_row.lowest_balance_date,
        snaive_risk_flag=fc_row.snaive_risk_flag,
        health_score=float(hs_row.score),
        health_band=hs_row.band,
        health_band_label=hs_row.band_label,
        lowest_component=hs_row.lowest_component,
        lowest_component_reason=str(lowest_reason),
        components=hs_row.components,
        raw_metrics=raw_metrics_clean,
        is_partial_score=hs_row.is_partial,
        daily_series=[ForecastDayResponse.model_validate(d) for d in fc_row.daily_series],
        actions=[
            ActionResponse(
                id=a.id,
                rank=a.rank,
                urgency=a.urgency,
                category=a.category,
                impact_inr=float(a.impact_inr),
                target_date=a.target_date,
                action_title=a.action_title,
                why_summary=a.why_summary,
                grounded_explanation=a.grounded_explanation,
                explanation_source=a.explanation_source,
                status=a.status,
            )
            for a in act_rows
        ],
        disclaimer=DASHBOARD_DISCLAIMER,
    )
    cache.set_json(c_key, resp.model_dump(mode="json"), ttl_seconds=900)
    return resp
