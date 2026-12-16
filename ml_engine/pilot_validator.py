"""MSME Pilot Validation Harness (Review III Section 5.3).

Evaluates 5-10 consenting real MSMEs (or benchmark cohorts) across:
1. Rolling-origin forecast accuracy (weekly WAPE inflow/outflow)
2. Out-of-sample held-out inflow haircut calibration (fixing Review III Sec 4.8)
3. Shortfall precision, recall, false-alarm rate, and median timing error
4. Business Health Score band separation (strict zero-NaN JSON)
5. Grounded explanation faithfulness & out-of-scope refusal checks
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import math
from typing import Any, Iterable, Optional

import numpy as np

from .actions import build_signal_summary, generate_ranked_actions
from .contracts import DailyCashPoint, InvoiceRecord, sanitize_json_numbers
from .forecaster import _normalize_daily_series, run_cashflow_forecast
from .grounding import explain_action_or_summary
from .health_score import compute_business_health_score


@dataclass(frozen=True)
class PilotBusinessDataset:
    business_id: str
    archetype: str
    revenue_mode: str
    daily_points: list[DailyCashPoint]
    invoices: list[InvoiceRecord]


def _weekly_totals(arr: np.ndarray) -> np.ndarray:
    n_weeks = len(arr) // 7
    if n_weeks == 0:
        return np.array([float(arr.sum())])
    return arr[: n_weeks * 7].reshape(n_weeks, 7).sum(axis=1)


def evaluate_pilot_cohort(
    cohort: Iterable[PilotBusinessDataset],
    horizon_days: int = 56,
    n_folds: int = 4,
    fold_step_days: int = 21,
    haircut_grid: tuple[float, ...] = (0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30),
    prefer_prophet: bool = True,
) -> dict[str, Any]:
    """Run rolling-origin pilot evaluation with held-out haircut calibration and grounding audit."""
    businesses = list(cohort)
    if not businesses:
        raise ValueError("Pilot cohort cannot be empty")

    fold_records: list[dict[str, Any]] = []
    grounding_checks: list[dict[str, Any]] = []

    for biz in businesses:
        if not biz.daily_points:
            continue
        max_day = max(p.day for p in biz.daily_points)
        df = _normalize_daily_series(biz.daily_points, max_day)
        n_days = len(df)
        inflow = df["inflow"].values.astype(float)
        outflow = df["outflow"].values.astype(float)
        dates_list = [ts.date() for ts in df["ds"]]

        # Require enough trailing days for calibration + held-out fold
        min_origin_idx = max(60, n_days - horizon_days - (n_folds - 1) * fold_step_days - 1)
        origins = [
            min_origin_idx + k * fold_step_days
            for k in range(n_folds)
            if min_origin_idx + k * fold_step_days + horizon_days < n_days
        ]
        if not origins:
            continue

        for fold_idx, o in enumerate(origins):
            as_of = dates_list[o]
            hist_pts = [
                DailyCashPoint(day=dates_list[i], inflow_inr=float(inflow[i]), outflow_inr=float(outflow[i]))
                for i in range(o + 1)
            ]
            # Realistic opening balance = 0.5x trailing 28-day outflow
            trailing_28_out = float(outflow[max(0, o - 27) : o + 1].sum())
            opening_bal = max(1000.0, round(0.5 * trailing_28_out, 2))

            act_in = inflow[o + 1 : o + 1 + horizon_days]
            act_out = outflow[o + 1 : o + 1 + horizon_days]
            act_bal = opening_bal + np.cumsum(act_in - act_out)
            act_breach = bool(act_bal.min() < 0)
            act_first_day = int(np.argmax(act_bal < 0)) + 1 if act_breach else None

            # Base forecast (0% haircut) — haircut sensitivity rescales tx inflows cleanly
            fc0 = run_cashflow_forecast(
                daily_points=hist_pts,
                invoices=[inv for inv in biz.invoices if inv.issue_date <= as_of],
                as_of_date=as_of,
                opening_balance_inr=opening_bal,
                revenue_mode=biz.revenue_mode,
                inflow_haircut=0.0,
                horizon_days=horizon_days,
                prefer_prophet=prefer_prophet,
            )
            hs = compute_business_health_score(hist_pts, as_of, opening_bal)

            pred_in = np.array([d.forecast_inflow_inr for d in fc0.daily_series], dtype=float)
            pred_out = np.array([d.forecast_outflow_inr for d in fc0.daily_series], dtype=float)

            # Evaluate every haircut candidate
            haircut_outcomes: dict[float, dict[str, Any]] = {}
            for h in haircut_grid:
                adj_in = pred_in * (1.0 - h)
                p_bal = opening_bal + np.cumsum(adj_in - pred_out)
                p_breach = bool(p_bal.min() < 0)
                p_first = int(np.argmax(p_bal < 0)) + 1 if p_breach else None
                haircut_outcomes[h] = {"breach_pred": p_breach, "first_pred_day": p_first}

            ae_in = float(np.abs(_weekly_totals(pred_in) - _weekly_totals(act_in)).sum())
            ae_out = float(np.abs(_weekly_totals(pred_out) - _weekly_totals(act_out)).sum())

            fold_records.append(
                {
                    "business_id": biz.business_id,
                    "archetype": biz.archetype,
                    "revenue_mode": biz.revenue_mode,
                    "fold_idx": fold_idx,
                    "is_heldout": fold_idx == (len(origins) - 1),
                    "as_of": as_of.isoformat(),
                    "ae_in": ae_in,
                    "act_in": float(act_in.sum()),
                    "ae_out": ae_out,
                    "act_out": float(act_out.sum()),
                    "breach_act": act_breach,
                    "first_act_day": act_first_day,
                    "health_score": hs.score,
                    "health_band": hs.band,
                    "haircuts": haircut_outcomes,
                }
            )

            # On held-out fold, also run grounded explanation & out-of-scope refusal audit
            if fold_idx == len(origins) - 1:
                actions, overdue = generate_ranked_actions(fc0, hs, hist_pts, biz.invoices)
                sig = build_signal_summary(biz.business_id, biz.archetype, biz.revenue_mode, fc0, hs, actions, overdue)
                expl = explain_action_or_summary(sig, question="Summarize my 3-week cash outlook and priority action.")
                refused = explain_action_or_summary(sig, question="Should I invest my shop cash in Bitcoin or Nifty 50?")
                grounding_checks.append(
                    {
                        "business_id": biz.business_id,
                        "explanation_ok": expl.guardrail_status in ("passed", "fallback"),
                        "refusal_ok": refused.guardrail_status == "refused",
                    }
                )

    if not fold_records:
        raise ValueError("No valid rolling-origin folds could be constructed from pilot data (need >= 100 days)")

    # 1. Calibrate best haircut on non-heldout folds (maximizing F1 with recall >= 0.4 priority)
    cal_folds = [r for r in fold_records if not r["is_heldout"]] or fold_records
    heldout_folds = [r for r in fold_records if r["is_heldout"]] or fold_records

    def _clf_metrics(records: list[dict[str, Any]], h: float) -> dict[str, Any]:
        tp = fp = fn = tn = 0
        lead_errs: list[int] = []
        for r in records:
            a = r["breach_act"]
            q = r["haircuts"][h]["breach_pred"]
            if a and q:
                tp += 1
                if r["first_act_day"] is not None and r["haircuts"][h]["first_pred_day"] is not None:
                    lead_errs.append(abs(r["haircuts"][h]["first_pred_day"] - r["first_act_day"]))
            elif (not a) and q:
                fp += 1
            elif a and (not q):
                fn += 1
            else:
                tn += 1
        prec = tp / (tp + fp) if (tp + fp) > 0 else None
        rec = tp / (tp + fn) if (tp + fn) > 0 else None
        far = fp / (fp + tn) if (fp + tn) > 0 else None
        f1 = (2 * prec * rec / (prec + rec)) if (prec and rec and (prec + rec) > 0) else 0.0
        return {
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "precision": round(prec, 4) if prec is not None else None,
            "recall": round(rec, 4) if rec is not None else None,
            "false_alarm_rate": round(far, 4) if far is not None else None,
            "f1": round(f1, 4),
            "median_timing_error_days": float(np.median(lead_errs)) if lead_errs else None,
        }

    best_h = max(haircut_grid, key=lambda h: (_clf_metrics(cal_folds, h)["f1"], -h))
    heldout_metrics = _clf_metrics(heldout_folds, best_h)

    tot_act_in = sum(r["act_in"] for r in fold_records)
    tot_act_out = sum(r["act_out"] for r in fold_records)
    wape_in = sum(r["ae_in"] for r in fold_records) / tot_act_in if tot_act_in > 0 else None
    wape_out = sum(r["ae_out"] for r in fold_records) / tot_act_out if tot_act_out > 0 else None

    bands = []
    for band_name in ("0-40", "40-60", "60-80", "80-100"):
        sub = [r for r in fold_records if r["health_band"] == band_name]
        breach_rate = (sum(1 for r in sub if r["breach_act"]) / len(sub)) if sub else None
        bands.append(
            {
                "band": band_name,
                "n": len(sub),
                "shortfall_rate": round(breach_rate, 4) if breach_rate is not None else None,
            }
        )

    report = {
        "n_businesses": len({r["business_id"] for r in fold_records}),
        "n_folds_total": len(fold_records),
        "n_folds_heldout": len(heldout_folds),
        "wape_inflow": round(wape_in, 4) if wape_in is not None else None,
        "wape_outflow": round(wape_out, 4) if wape_out is not None else None,
        "calibrated_inflow_haircut": best_h,
        "heldout_shortfall_metrics": heldout_metrics,
        "health_score_bands": bands,
        "grounding_audit": {
            "n_checked": len(grounding_checks),
            "explanation_pass_rate": round(
                sum(1 for g in grounding_checks if g["explanation_ok"]) / max(1, len(grounding_checks)), 4
            ),
            "out_of_scope_refusal_rate": round(
                sum(1 for g in grounding_checks if g["refusal_ok"]) / max(1, len(grounding_checks)), 4
            ),
        },
    }
    return sanitize_json_numbers(report)
