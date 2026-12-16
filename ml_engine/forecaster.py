"""Tiered cash-flow forecasting engine aligned with Review III findings.

- Uses Prophet for calendar-driven outflows and daily-cash inflows (when >=180 days history).
- Applies configurable inflow haircut (default 10%) to counter Prophet's +16% optimism bias.
- For invoice-driven MSMEs, replaces Days 1-30 transaction-based inflow with the Receivables
  Expected-Collection schedule to avoid double-counting.
- Retains Seasonal Naive (364-day) as a permanent secondary shortfall risk signal when >=364d data exists.
- Never includes pruned XGBoost or 50/50 ensemble models.
"""

from __future__ import annotations

from datetime import date, timedelta
import logging
import math
import warnings
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from .calendar_in import (
    build_dom_regressor_frame,
    get_indian_holidays_df,
    select_active_dom_regressors,
)
from .contracts import (
    DailyCashPoint,
    ForecastDayPoint,
    ForecastResult,
    InvoiceRecord,
    ensure_finite,
)
from .receivables import project_open_payables, project_open_receivables

logging.getLogger("cmdstanpy").setLevel(logging.CRITICAL)
logging.getLogger("prophet").setLevel(logging.CRITICAL)


def _normalize_daily_series(
    points: Iterable[DailyCashPoint],
    as_of_date: date,
) -> pd.DataFrame:
    """Aggregate transactions to a continuous daily DataFrame ending at as_of_date."""
    pts = list(points)
    if not pts:
        idx = pd.date_range(as_of_date, as_of_date, freq="D")
        return pd.DataFrame({"ds": idx, "inflow": [0.0], "outflow": [0.0]})

    raw = pd.DataFrame(
        [
            {"ds": pd.Timestamp(p.day), "inflow": max(0.0, float(p.inflow_inr)), "outflow": max(0.0, float(p.outflow_inr))}
            for p in pts
            if p.day <= as_of_date
        ]
    )
    if raw.empty:
        idx = pd.date_range(as_of_date, as_of_date, freq="D")
        return pd.DataFrame({"ds": idx, "inflow": [0.0], "outflow": [0.0]})

    grouped = raw.groupby("ds", as_index=False).sum()
    min_ds = grouped["ds"].min()
    max_ds = pd.Timestamp(as_of_date)
    full_idx = pd.date_range(min_ds, max_ds, freq="D")
    merged = pd.DataFrame({"ds": full_idx}).merge(grouped, on="ds", how="left").fillna(0.0)
    return merged


def _weekday_4wk_forecast(series: np.ndarray, dates: pd.DatetimeIndex, future_dates: pd.DatetimeIndex) -> np.ndarray:
    """Trailing 4-week weekday average (or available window if <28 days)."""
    window = min(28, len(series))
    if window == 0:
        return np.zeros(len(future_dates), dtype=float)
    w_vals = series[-window:]
    w_dow = dates[-window:].day_of_week.values
    overall = float(np.mean(w_vals)) if len(w_vals) else 0.0
    means = np.array([float(w_vals[w_dow == k].mean()) if (w_dow == k).any() else overall for k in range(7)])
    return np.clip(means[future_dates.day_of_week.values], 0.0, None)


def _fit_prophet_series(
    dates: pd.DatetimeIndex,
    values: np.ndarray,
    future_dates: pd.DatetimeIndex,
) -> Optional[np.ndarray]:
    """Fit Prophet with Review III hyperparameters + dynamic Indian calendar. Returns None if unavailable."""
    try:
        from prophet import Prophet  # type: ignore
    except Exception:
        return None

    if len(dates) < 30 or float(np.sum(values)) <= 0.0:
        return np.zeros(len(future_dates), dtype=float)

    active_doms = select_active_dom_regressors(dates, min_occurrences=3)
    hol_df = get_indian_holidays_df(dates[0].date(), future_dates[-1].date())
    df_train = pd.DataFrame({"ds": dates, "y": values})
    if active_doms:
        df_train = pd.concat([df_train, build_dom_regressor_frame(dates, active_doms).reset_index(drop=True)], axis=1)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = Prophet(
            weekly_seasonality=True,
            yearly_seasonality=False,
            daily_seasonality=False,
            changepoint_prior_scale=0.05,
            holidays=hol_df if not hol_df.empty else None,
        )
        for d in active_doms:
            m.add_regressor(f"d{d}")
        m.fit(df_train)

        df_fut = pd.DataFrame({"ds": future_dates})
        if active_doms:
            df_fut = pd.concat([df_fut, build_dom_regressor_frame(future_dates, active_doms).reset_index(drop=True)], axis=1)
        pred = m.predict(df_fut)["yhat"].values
    return np.clip(np.nan_to_num(pred, nan=0.0, posinf=0.0, neginf=0.0), 0.0, None)


def run_cashflow_forecast(
    daily_points: Iterable[DailyCashPoint],
    invoices: Iterable[InvoiceRecord],
    as_of_date: date,
    opening_balance_inr: float,
    revenue_mode: str = "daily_cash",
    inflow_haircut: float = 0.10,
    horizon_days: int = 56,
    overdraft_limit_inr: float = 0.0,
    prefer_prophet: bool = True,
) -> ForecastResult:
    """Execute tiered forecasting, receivables overlay, uncertainty cones, and snaive check."""
    haircut = float(np.clip(ensure_finite(inflow_haircut, 0.10) or 0.0, 0.0, 0.30))
    open_bal = float(ensure_finite(opening_balance_inr, 0.0) or 0.0)
    od_limit = max(0.0, float(ensure_finite(overdraft_limit_inr, 0.0) or 0.0))

    df = _normalize_daily_series(daily_points, as_of_date)
    coverage_days = int(len(df)) if len(list(daily_points)) > 0 else 0
    dates = pd.DatetimeIndex(df["ds"])
    inflow_hist = df["inflow"].values.astype(float)
    outflow_hist = df["outflow"].values.astype(float)

    future_dates = pd.date_range(as_of_date + timedelta(days=1), periods=horizon_days, freq="D")
    inv_list = list(invoices)
    rec_schedule, _ = project_open_receivables(inv_list, as_of_date, horizon_days)
    pay_schedule = project_open_payables(inv_list, as_of_date, horizon_days)

    rec_arr = np.array([rec_schedule.get(d.date(), 0.0) for d in future_dates], dtype=float)
    pay_arr = np.array([pay_schedule.get(d.date(), 0.0) for d in future_dates], dtype=float)

    # Determine model tier per Review III cold-start & revenue_mode rules
    if coverage_days < 28:
        model_tier = "cold_start_rules"
        confidence_tier = "low"
        base_in = np.full(horizon_days, float(np.mean(inflow_hist)) if coverage_days > 0 else 0.0)
        base_out = np.full(horizon_days, float(np.mean(outflow_hist)) if coverage_days > 0 else 0.0)
    elif coverage_days < 180:
        model_tier = "rolling_baseline"
        confidence_tier = "medium"
        base_in = _weekday_4wk_forecast(inflow_hist, dates, future_dates)
        base_out = _weekday_4wk_forecast(outflow_hist, dates, future_dates)
    else:
        confidence_tier = "high"
        p_out = _fit_prophet_series(dates, outflow_hist, future_dates) if prefer_prophet else None
        p_in = _fit_prophet_series(dates, inflow_hist, future_dates) if prefer_prophet else None
        if p_out is not None and p_in is not None:
            base_out = p_out
            base_in = p_in
            model_tier = "prophet_outflow_plus_receivables" if revenue_mode == "invoice_driven" else "prophet_primary"
        else:
            model_tier = "rolling_baseline"
            base_in = _weekday_4wk_forecast(inflow_hist, dates, future_dates)
            base_out = _weekday_4wk_forecast(outflow_hist, dates, future_dates)

    # Apply inflow haircut to transaction-derived inflows
    adjusted_tx_in = base_in * (1.0 - haircut)

    # Avoid double-counting for invoice-driven businesses:
    # Days 1-30 use explicit open receivables schedule; Days 31-56 blend conservative discounted baseline.
    if revenue_mode == "invoice_driven":
        final_in = np.zeros(horizon_days, dtype=float)
        for idx in range(horizon_days):
            if idx < 30:
                final_in[idx] = rec_arr[idx]
            else:
                final_in[idx] = max(rec_arr[idx], adjusted_tx_in[idx] * 0.70)
    elif revenue_mode == "hybrid":
        final_in = np.where(rec_arr > 0, np.maximum(rec_arr, adjusted_tx_in * 0.5), adjusted_tx_in)
    else:
        # daily_cash: Prophet / rolling baseline is primary; include explicit B2B receivables only if present
        final_in = adjusted_tx_in + rec_arr

    # Outflows: add scheduled open payables if not already dominated by baseline
    # To prevent double-counting recurring supplier outflows when payables are small vs large, take max on invoice-driven days
    if revenue_mode in ("invoice_driven", "hybrid"):
        final_out = np.where(pay_arr > 0, np.maximum(base_out, pay_arr), base_out)
    else:
        final_out = base_out + pay_arr

    # Seasonal naive (364-day) permanent secondary benchmark when >= 364 days exist
    snaive_risk_flag: Optional[bool] = None
    if coverage_days >= 364:
        sn_in = inflow_hist[-364 : -364 + horizon_days]
        sn_out = outflow_hist[-364 : -364 + horizon_days]
        if len(sn_in) == horizon_days and len(sn_out) == horizon_days:
            sn_bal = open_bal + np.cumsum(sn_in - sn_out)
            snaive_risk_flag = bool(sn_bal.min() < -od_limit)

    # Estimate daily net dispersion for realistic p10 / p90 uncertainty bands
    net_hist = inflow_hist - outflow_hist
    tail_window = min(60, len(net_hist))
    if tail_window >= 7:
        daily_sigma = float(np.std(net_hist[-tail_window:], ddof=1))
    elif coverage_days > 0:
        daily_sigma = float(max(np.mean(outflow_hist) * 0.25, 1000.0))
    else:
        daily_sigma = 0.0
    daily_sigma = max(0.0, ensure_finite(daily_sigma, 0.0) or 0.0)

    cum_net = np.cumsum(final_in - final_out)
    base_bal = open_bal + cum_net

    series: list[ForecastDayPoint] = []
    first_shortfall_day: Optional[int] = None
    first_shortfall_date: Optional[date] = None
    lowest_bal = float(base_bal[0]) if horizon_days > 0 else open_bal
    lowest_dt = future_dates[0].date() if horizon_days > 0 else as_of_date

    for i in range(horizon_days):
        day_num = i + 1
        dt = future_dates[i].date()
        # 80% operational confidence band (z = 1.28) widening as sqrt(day)
        spread = 1.28 * daily_sigma * math.sqrt(day_num) * 0.45
        b_val = round(float(ensure_finite(base_bal[i], 0.0) or 0.0), 2)
        p10_val = round(b_val - spread, 2)
        p90_val = round(b_val + spread, 2)

        if b_val < -od_limit and first_shortfall_day is None:
            first_shortfall_day = day_num
            first_shortfall_date = dt

        if b_val < lowest_bal:
            lowest_bal = b_val
            lowest_dt = dt

        series.append(
            ForecastDayPoint(
                day=dt,
                day_index=day_num,
                p10_balance_inr=p10_val,
                base_balance_inr=b_val,
                p90_balance_inr=p90_val,
                forecast_inflow_inr=round(float(final_in[i]), 2),
                forecast_outflow_inr=round(float(final_out[i]), 2),
                receivable_inflow_inr=round(float(rec_arr[i]), 2),
                payable_outflow_inr=round(float(pay_arr[i]), 2),
            )
        )

    return ForecastResult(
        as_of_date=as_of_date,
        horizon_days=horizon_days,
        model_tier=model_tier,
        haircut_applied=round(haircut, 3),
        opening_balance_inr=round(open_bal, 2),
        data_coverage_days=coverage_days,
        confidence_tier=confidence_tier,
        high_confidence_window_days=21,
        first_shortfall_day=first_shortfall_day,
        first_shortfall_date=first_shortfall_date,
        lowest_balance_inr=round(lowest_bal, 2),
        lowest_balance_date=lowest_dt,
        snaive_risk_flag=snaive_risk_flag,
        total_forecast_inflow_inr=round(float(np.sum(final_in)), 2),
        total_forecast_outflow_inr=round(float(np.sum(final_out)), 2),
        daily_sigma_inr=round(daily_sigma, 2),
        daily_series=series,
    )
