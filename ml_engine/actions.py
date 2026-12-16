"""Deterministic Action & Signal Engine ("WHAT + WHY") + SignalSummaryPayload builder."""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

import numpy as np

from .contracts import (
    ActionCandidate,
    DailyCashPoint,
    ForecastResult,
    HealthScoreResult,
    InvoiceRecord,
    SignalSummaryPayload,
)
from .receivables import OverdueReceivableInsight, project_open_receivables


def _fmt_inr(amount: float) -> str:
    """Format INR with exact whole-rupee integer for clean numeric/unit parity."""
    return f"₹{round(float(amount)):,.0f}"


def generate_ranked_actions(
    forecast: ForecastResult,
    health: HealthScoreResult,
    daily_points: Iterable[DailyCashPoint],
    invoices: Iterable[InvoiceRecord],
) -> tuple[list[ActionCandidate], list[OverdueReceivableInsight]]:
    """Produce top 5 deterministic ranked actions with exact INR values and dates."""
    inv_list = list(invoices)
    _, overdue_list = project_open_receivables(inv_list, forecast.as_of_date, forecast.horizon_days)
    candidates: list[tuple[float, ActionCandidate]] = []

    pts = [p for p in daily_points if p.day <= forecast.as_of_date]
    recent_out = [p.outflow_inr for p in pts[-28:]] if pts else []
    median_daily_out = float(np.median(recent_out)) if recent_out else 0.0
    mean_daily_out = float(np.mean(recent_out)) if recent_out else 0.0
    shortfall_imminent = forecast.first_shortfall_day is not None and forecast.first_shortfall_day <= 21

    # Rule 1: Collect overdue receivables (especially critical if cash is tight)
    for ov in overdue_list[:2]:
        urgency = "critical" if (shortfall_imminent or forecast.lowest_balance_inr < 0) else "high"
        priority_score = ov.outstanding_inr * (2.2 if urgency == "critical" else 1.4)
        amt_int = round(ov.outstanding_inr, 2)
        title = f"Follow up with {ov.counterparty_name} for overdue invoice {ov.invoice_number}"
        why = (
            f"Invoice {ov.invoice_number} for {_fmt_inr(amt_int)} is {ov.days_overdue} days overdue "
            f"(due {ov.due_date.isoformat()}). Collecting it directly lifts near-term cash."
        )
        expl = (
            f"Action: Contact {ov.counterparty_name} today to collect {_fmt_inr(amt_int)} for invoice {ov.invoice_number}. "
            f"Why: This receipt is {ov.days_overdue} days past its {ov.due_date.isoformat()} due date and improves liquidity immediately."
        )
        candidates.append(
            (
                priority_score,
                ActionCandidate(
                    rank=0,
                    urgency=urgency,
                    category="collect_receivable",
                    impact_inr=amt_int,
                    target_date=forecast.as_of_date,
                    action_title=title,
                    why_summary=why,
                    structured_payload={
                        "counterparty": ov.counterparty_name,
                        "invoice_number": ov.invoice_number,
                        "amount_inr": round(amt_int),
                        "days_overdue": ov.days_overdue,
                        "due_date": ov.due_date.isoformat(),
                    },
                    deterministic_explanation=expl,
                ),
            )
        )

    # Rule 2: Defer/extend major outflow spike causing shortfall in next 21 days
    early_window = forecast.daily_series[:21]
    if forecast.first_shortfall_day is not None and early_window:
        spike_day = max(early_window, key=lambda d: d.forecast_outflow_inr)
        if spike_day.forecast_outflow_inr > max(1000.0, median_daily_out * 1.5, mean_daily_out * 1.3):
            out_amt = round(spike_day.forecast_outflow_inr)
            low_amt = abs(round(forecast.lowest_balance_inr))
            urgency = "critical" if forecast.first_shortfall_day <= 7 else "high"
            priority_score = float(out_amt) * (2.0 if urgency == "critical" else 1.5)
            title = f"Seek a 7-day payment extension around {spike_day.day.isoformat()}"
            why = (
                f"Projected outflows spike to {_fmt_inr(out_amt)} on {spike_day.day.isoformat()}, "
                f"pushing balance toward a shortfall by {forecast.first_shortfall_date.isoformat()} (low of -{_fmt_inr(low_amt)})."
            )
            expl = (
                f"Action: Ask your supplier/vendor scheduled for {spike_day.day.isoformat()} for a 7-day extension on {_fmt_inr(out_amt)}. "
                f"Why: Your balance is projected to dip to -{_fmt_inr(low_amt)} on {forecast.lowest_balance_date.isoformat()}."
            )
            candidates.append(
                (
                    priority_score,
                    ActionCandidate(
                        rank=0,
                        urgency=urgency,
                        category="extend_payable",
                        impact_inr=float(out_amt),
                        target_date=spike_day.day,
                        action_title=title,
                        why_summary=why,
                        structured_payload={
                            "spike_date": spike_day.day.isoformat(),
                            "outflow_inr": out_amt,
                            "first_shortfall_date": forecast.first_shortfall_date.isoformat(),
                            "lowest_balance_inr": round(forecast.lowest_balance_inr),
                            "extension_days": 7,
                        },
                        deterministic_explanation=expl,
                    ),
                )
            )

    # Rule 3: Ring-fence statutory / fixed calendar obligations (1st, 5th, 10th, 15th, 20th)
    statutory_days = [d for d in early_window if d.day.day in (1, 5, 10, 15, 20) and d.forecast_outflow_inr > 0]
    if statutory_days:
        biggest_stat = max(statutory_days, key=lambda d: d.forecast_outflow_inr)
        stat_amt = round(biggest_stat.forecast_outflow_inr)
        if stat_amt > forecast.opening_balance_inr * 0.25 or forecast.first_shortfall_day is not None:
            urgency = "high" if forecast.first_shortfall_day is not None else "medium"
            title = f"Reserve {_fmt_inr(stat_amt)} ahead of {biggest_stat.day.isoformat()} fixed obligations"
            why = (
                f"Calendar obligations (rent/salary/utilities/EMI/GST) on {biggest_stat.day.isoformat()} "
                f"require {_fmt_inr(stat_amt)} against current cash of {_fmt_inr(forecast.opening_balance_inr)}."
            )
            expl = (
                f"Action: Ring-fence {_fmt_inr(stat_amt)} before {biggest_stat.day.isoformat()} for upcoming statutory/fixed payments. "
                f"Why: Your opening balance is {_fmt_inr(forecast.opening_balance_inr)} and this scheduled outflow is a major cash commitment."
            )
            candidates.append(
                (
                    float(stat_amt) * 1.1,
                    ActionCandidate(
                        rank=0,
                        urgency=urgency,
                        category="reserve_statutory",
                        impact_inr=float(stat_amt),
                        target_date=biggest_stat.day,
                        action_title=title,
                        why_summary=why,
                        structured_payload={
                            "target_date": biggest_stat.day.isoformat(),
                            "reserve_inr": stat_amt,
                            "opening_balance_inr": round(forecast.opening_balance_inr),
                        },
                        deterministic_explanation=expl,
                    ),
                )
            )

    # Rule 4: Negative 90-day cash margin check
    margin90 = health.raw_metrics.get("margin90")
    if margin90 is not None and margin90 < 0.0:
        margin_pct = round(abs(margin90) * 100.0, 1)
        gap_inr = max(0.0, forecast.total_forecast_outflow_inr - forecast.total_forecast_inflow_inr)
        title = "Review discretionary outgoings to close negative cash margin"
        why = (
            f"Your 90-day cash margin is -{margin_pct}%, with 56-day projected outgoings of "
            f"{_fmt_inr(forecast.total_forecast_outflow_inr)} exceeding inflows of {_fmt_inr(forecast.total_forecast_inflow_inr)}."
        )
        expl = (
            f"Action: Audit non-essential vendor and discretionary expenses this week. "
            f"Why: Your 90-day cash margin is -{margin_pct}%, leaving a projected 56-day net gap of {_fmt_inr(gap_inr)}."
        )
        candidates.append(
            (
                max(gap_inr, 5000.0),
                ActionCandidate(
                    rank=0,
                    urgency="medium",
                    category="trim_discretionary",
                    impact_inr=round(gap_inr, 2),
                    target_date=forecast.as_of_date,
                    action_title=title,
                    why_summary=why,
                    structured_payload={
                        "margin_pct": -margin_pct,
                        "gap_inr": round(gap_inr),
                    },
                    deterministic_explanation=expl,
                ),
            )
        )

    # Rule 5: Regulated Lending Referral Option (strictly Review III gate: score >= 60 & no shortfall)
    if health.score >= 60.0 and forecast.first_shortfall_day is None and health.data_coverage_days >= 28:
        title = "Optional: Review pre-qualified working-capital credit lines"
        why = (
            f"Your Health Score is {round(health.score)} ({health.band_label}) with no shortfall projected over "
            f"{forecast.horizon_days} days. Eligible for neutral, opt-in lender offers."
        )
        expl = (
            f"Action: If you are planning inventory or growth expansion, review optional working-capital offers with full Key Facts Statements. "
            f"Why: Your Health Score is {round(health.score)} out of 100 and no cash shortfall is projected in the next {forecast.horizon_days} days."
        )
        candidates.append(
            (
                1000.0,
                ActionCandidate(
                    rank=0,
                    urgency="low",
                    category="working_capital_option",
                    impact_inr=0.0,
                    target_date=None,
                    action_title=title,
                    why_summary=why,
                    structured_payload={
                        "health_score": round(health.score),
                        "horizon_days": forecast.horizon_days,
                    },
                    deterministic_explanation=expl,
                ),
            )
        )

    # Cold-start fallback guidance if no specific triggers fired
    if not candidates:
        title = "Upload 90+ days of bank or invoice history to unlock tighter early warnings"
        why = (
            f"Current balance is {_fmt_inr(forecast.opening_balance_inr)} based on {health.data_coverage_days} days of ledger data."
        )
        expl = (
            f"Action: Keep uploading recent bank statements and open invoices weekly. "
            f"Why: Only {health.data_coverage_days} days of data are available; more history sharpens shortfall timing."
        )
        candidates.append(
            (
                500.0,
                ActionCandidate(
                    rank=0,
                    urgency="low",
                    category="data_hygiene",
                    impact_inr=0.0,
                    target_date=forecast.as_of_date,
                    action_title=title,
                    why_summary=why,
                    structured_payload={"data_coverage_days": health.data_coverage_days},
                    deterministic_explanation=expl,
                ),
            )
        )

    candidates.sort(key=lambda item: item[0], reverse=True)
    ranked: list[ActionCandidate] = []
    for idx, (_, cand) in enumerate(candidates[:5], start=1):
        ranked.append(
            ActionCandidate(
                rank=idx,
                urgency=cand.urgency,
                category=cand.category,
                impact_inr=cand.impact_inr,
                target_date=cand.target_date,
                action_title=cand.action_title,
                why_summary=cand.why_summary,
                structured_payload=cand.structured_payload,
                deterministic_explanation=cand.deterministic_explanation,
            )
        )
    return ranked, overdue_list


def build_signal_summary(
    business_name: str,
    archetype: str,
    revenue_mode: str,
    forecast: ForecastResult,
    health: HealthScoreResult,
    actions: list[ActionCandidate],
    overdue_list: list[OverdueReceivableInsight],
) -> SignalSummaryPayload:
    """Build strict SignalSummaryPayload with typed numeric+unit whitelists for grounding verification."""
    top_ov = overdue_list[0] if overdue_list else None
    ov_total = round(sum(o.outstanding_inr for o in overdue_list), 2)

    inr_vals: set[float] = {
        round(forecast.opening_balance_inr),
        round(forecast.lowest_balance_inr),
        round(abs(forecast.lowest_balance_inr)),
        round(forecast.total_forecast_inflow_inr),
        round(forecast.total_forecast_outflow_inr),
        round(ov_total),
    }
    days_vals: set[float] = {
        float(forecast.horizon_days),
        float(forecast.high_confidence_window_days),
        float(health.data_coverage_days),
    }
    if forecast.first_shortfall_day is not None:
        days_vals.add(float(forecast.first_shortfall_day))
    if health.raw_metrics.get("runway_days") is not None:
        days_vals.add(float(round(float(health.raw_metrics["runway_days"]), 1)))
        days_vals.add(float(round(float(health.raw_metrics["runway_days"]))))

    pct_vals: set[float] = {round(forecast.haircut_applied * 100.0, 1)}
    if health.raw_metrics.get("margin90") is not None:
        m_pct = round(float(health.raw_metrics["margin90"]) * 100.0, 1)
        pct_vals.add(m_pct)
        pct_vals.add(abs(m_pct))
    if health.raw_metrics.get("top10_share") is not None:
        pct_vals.add(round(float(health.raw_metrics["top10_share"]) * 100.0, 1))

    score_vals: set[float] = {round(health.score, 2), float(round(health.score)), 100.0, 40.0, 60.0, 80.0}

    allowed_dates: set[str] = {
        forecast.as_of_date.isoformat(),
        forecast.lowest_balance_date.isoformat(),
    }
    if forecast.first_shortfall_date:
        allowed_dates.add(forecast.first_shortfall_date.isoformat())

    action_dicts: list[dict[str, Any]] = []
    for a in actions:
        if a.impact_inr > 0:
            inr_vals.add(round(a.impact_inr))
        if a.target_date:
            allowed_dates.add(a.target_date.isoformat())
        for k, v in a.structured_payload.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if k.endswith("_inr"):
                    inr_vals.add(round(float(v)))
                    inr_vals.add(abs(round(float(v))))
                elif "days" in k:
                    days_vals.add(float(v))
                elif "pct" in k:
                    pct_vals.add(abs(float(v)))
                elif "score" in k:
                    score_vals.add(float(v))
            elif isinstance(v, str) and len(v) == 10 and v[4:5] == "-":
                allowed_dates.add(v)
        action_dicts.append(
            {
                "rank": a.rank,
                "urgency": a.urgency,
                "category": a.category,
                "action_title": a.action_title,
                "why_summary": a.why_summary,
                "impact_inr": round(a.impact_inr),
                "target_date": a.target_date.isoformat() if a.target_date else None,
            }
        )

    if top_ov:
        inr_vals.add(round(top_ov.outstanding_inr))
        days_vals.add(float(top_ov.days_overdue))
        allowed_dates.add(top_ov.due_date.isoformat())

    return SignalSummaryPayload(
        business_name=business_name,
        archetype=archetype,
        revenue_mode=revenue_mode,
        as_of_date=forecast.as_of_date.isoformat(),
        opening_balance_inr=round(forecast.opening_balance_inr),
        health_score=round(health.score, 2),
        health_band=health.band,
        health_band_label=health.band_label,
        lowest_component=health.lowest_component,
        lowest_component_reason=health.lowest_component_reason,
        data_coverage_days=health.data_coverage_days,
        confidence_tier=forecast.confidence_tier,
        high_confidence_window_days=forecast.high_confidence_window_days,
        haircut_pct=round(forecast.haircut_applied * 100.0, 1),
        first_shortfall_day=forecast.first_shortfall_day,
        first_shortfall_date=forecast.first_shortfall_date.isoformat() if forecast.first_shortfall_date else None,
        lowest_balance_inr=round(forecast.lowest_balance_inr),
        lowest_balance_date=forecast.lowest_balance_date.isoformat(),
        forecast_inflow_56d_inr=round(forecast.total_forecast_inflow_inr),
        forecast_outflow_56d_inr=round(forecast.total_forecast_outflow_inr),
        overdue_receivables_total_inr=round(ov_total),
        overdue_receivables_count=len(overdue_list),
        top_overdue_customer=top_ov.counterparty_name if top_ov else None,
        top_overdue_amount_inr=round(top_ov.outstanding_inr) if top_ov else None,
        top_overdue_days=top_ov.days_overdue if top_ov else None,
        top_actions=action_dicts,
        allowed_units={
            "inr": sorted(inr_vals),
            "days": sorted(days_vals),
            "percent": sorted(pct_vals),
            "score": sorted(score_vals),
        },
        allowed_dates=sorted(allowed_dates),
    )
