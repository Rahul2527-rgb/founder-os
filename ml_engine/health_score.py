"""Business Health Score computation aligned with Review III Appendix B.

Hardened against:
- Cold-start (<28d / <90d / <180d history): partial component scoring with weight renormalization
- Division by zero (zero outflow or zero inflow periods)
- Raw NaN emission (strict finite sanitization; missing metrics serialize as None)
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from .contracts import DailyCashPoint, HealthScoreResult, ensure_finite
from .forecaster import _normalize_daily_series

WEIGHTS: dict[str, float] = {
    "runway": 0.35,
    "margin": 0.25,
    "trend": 0.15,
    "stability": 0.15,
    "lumpiness": 0.10,
}

COMPONENT_LABELS: dict[str, str] = {
    "runway": "Cash runway",
    "margin": "90-day cash margin",
    "trend": "90-day inflow trend",
    "stability": "Weekly inflow stability",
    "lumpiness": "Receipt concentration",
}


def _score_band(score: float) -> tuple[str, str]:
    if score < 40.0:
        return "0-40", "critical"
    if score < 60.0:
        return "40-60", "watch"
    if score < 80.0:
        return "60-80", "stable"
    return "80-100", "strong"


def compute_business_health_score(
    daily_points: Iterable[DailyCashPoint],
    as_of_date: date,
    opening_balance_inr: float,
) -> HealthScoreResult:
    """Compute Review III 5-component Business Health Score with cold-start and zero-div safety."""
    pts = list(daily_points)
    open_bal = float(ensure_finite(opening_balance_inr, 0.0) or 0.0)

    if not pts:
        # Extreme zero-data cold start
        runway_days = 0.0 if open_bal <= 0 else 45.0
        comp_runway = float(np.clip(runway_days / 45.0, 0.0, 1.0))
        score = round(comp_runway * 100.0, 2)
        band, band_label = _score_band(score)
        return HealthScoreResult(
            as_of_date=as_of_date,
            score=score,
            band=band,
            band_label=band_label,
            lowest_component="runway",
            lowest_component_reason="No historical transaction data uploaded yet; score reflects opening cash only.",
            components={"runway": round(comp_runway, 4), "margin": None, "trend": None, "stability": None, "lumpiness": None},
            raw_metrics={"runway_days": round(runway_days, 2), "margin90": None, "trend": None, "weekly_cv": None, "top10_share": None},
            data_coverage_days=0,
            is_partial=True,
        )

    df = _normalize_daily_series(pts, as_of_date)
    n_days = int(len(df))
    inflow = df["inflow"].values.astype(float)
    outflow = df["outflow"].values.astype(float)

    components: dict[str, Optional[float]] = {k: None for k in WEIGHTS}
    raw_metrics: dict[str, Optional[float]] = {
        "runway_days": None,
        "margin90": None,
        "trend": None,
        "weekly_cv": None,
        "top10_share": None,
    }

    # 1. Runway (trailing 28d or available)
    w28 = min(28, n_days)
    out28_mean = float(outflow[-w28:].mean()) if w28 > 0 else 0.0
    if out28_mean > 1e-6:
        runway_days = max(0.0, open_bal / out28_mean)
    else:
        runway_days = 45.0 if open_bal > 0 else 0.0
    raw_metrics["runway_days"] = round(float(ensure_finite(runway_days, 0.0) or 0.0), 2)
    components["runway"] = round(float(np.clip(runway_days / 45.0, 0.0, 1.0)), 4)

    # 2. Cash margin (trailing 90d or available >= 14d)
    if n_days >= 14:
        w90 = min(90, n_days)
        in90 = float(inflow[-w90:].sum())
        out90 = float(outflow[-w90:].sum())
        if in90 > 1e-6:
            margin90 = (in90 - out90) / in90
        elif out90 > 1e-6:
            margin90 = -1.0
        else:
            margin90 = 0.0
        raw_metrics["margin90"] = round(float(ensure_finite(margin90, 0.0) or 0.0), 4)
        components["margin"] = round(float(np.clip((margin90 + 0.05) / 0.20, 0.0, 1.0)), 4)

    # 3. Inflow trend (requires >= 180 days: last 90d vs prior 90d)
    if n_days >= 180:
        in_last90 = float(inflow[-90:].sum())
        in_prev90 = float(inflow[-180:-90].sum())
        if in_prev90 > 1.0:
            trend = in_last90 / in_prev90
        elif in_last90 > 0.0:
            trend = 1.2
        else:
            trend = 1.0
        raw_metrics["trend"] = round(float(ensure_finite(trend, 1.0) or 1.0), 4)
        components["trend"] = round(float(np.clip((trend - 0.9) / 0.3, 0.0, 1.0)), 4)

    # 4. Weekly inflow stability (requires >= 28 days / 4 full weeks, ideally 13 weeks)
    if n_days >= 28:
        n_weeks = min(13, n_days // 7)
        wk_slice = inflow[-(n_weeks * 7) :].reshape(n_weeks, 7).sum(axis=1)
        wk_mean = float(wk_slice.mean())
        if wk_mean > 1.0:
            cv = float(wk_slice.std(ddof=0) / wk_mean)
        else:
            cv = 0.8
        raw_metrics["weekly_cv"] = round(float(ensure_finite(cv, 0.8) or 0.8), 4)
        components["stability"] = round(float(np.clip(1.0 - cv / 0.8, 0.0, 1.0)), 4)

    # 5. Concentration / lumpiness (share of trailing window arriving in top 10% days)
    if n_days >= 14:
        w90 = min(90, n_days)
        d_slice = np.sort(inflow[-w90:])[::-1]
        top_k = max(1, int(round(w90 * 0.10)))
        total_in = float(d_slice.sum())
        top10_share = float(d_slice[:top_k].sum() / total_in) if total_in > 1.0 else 1.0
        raw_metrics["top10_share"] = round(float(ensure_finite(top10_share, 1.0) or 1.0), 4)
        components["lumpiness"] = round(float(np.clip(1.0 - (top10_share - 0.2) / 0.5, 0.0, 1.0)), 4)

    available = {k: v for k, v in components.items() if v is not None}
    is_partial = len(available) < len(WEIGHTS)
    weight_sum = sum(WEIGHTS[k] for k in available)

    if weight_sum > 0:
        score_val = 100.0 * sum(WEIGHTS[k] * float(v) for k, v in available.items()) / weight_sum
    else:
        score_val = 0.0
    score_val = round(float(np.clip(ensure_finite(score_val, 0.0) or 0.0, 0.0, 100.0)), 2)
    band, band_label = _score_band(score_val)

    lowest_comp = min(available.keys(), key=lambda k: float(available[k])) if available else "runway"
    reason = _format_lowest_reason(lowest_comp, raw_metrics, is_partial, n_days)

    return HealthScoreResult(
        as_of_date=as_of_date,
        score=score_val,
        band=band,
        band_label=band_label,
        lowest_component=lowest_comp,
        lowest_component_reason=reason,
        components=components,
        raw_metrics=raw_metrics,
        data_coverage_days=n_days,
        is_partial=is_partial,
    )


def _format_lowest_reason(
    lowest_comp: str,
    raw: dict[str, Optional[float]],
    is_partial: bool,
    n_days: int,
) -> str:
    prefix = f"Based on {n_days} days of history" if not is_partial else f"Partial score ({n_days} days of history)"
    if lowest_comp == "runway":
        days = raw.get("runway_days") or 0.0
        return f"{prefix}: opening cash covers {days:.1f} days of recent daily outgoings."
    if lowest_comp == "margin":
        m = (raw.get("margin90") or 0.0) * 100.0
        return f"{prefix}: 90-day net cash margin is {m:.1f}%."
    if lowest_comp == "trend":
        t = raw.get("trend") or 1.0
        return f"{prefix}: recent 90-day inflow ratio vs prior 90 days is {t:.2f}."
    if lowest_comp == "stability":
        cv = raw.get("weekly_cv") or 0.0
        return f"{prefix}: weekly inflow variability (CV) is {cv:.2f}."
    share = (raw.get("top10_share") or 0.0) * 100.0
    return f"{prefix}: {share:.1f}% of receipts arrive on the top 10% busiest days."
