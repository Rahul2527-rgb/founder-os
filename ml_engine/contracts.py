"""Pure domain contracts and finite-number guards for ml_engine."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional


def ensure_finite(value: float, default: Optional[float] = 0.0) -> Optional[float]:
    """Return a finite float or fallback default (never NaN or Inf)."""
    if value is None or isinstance(value, bool):
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(f):
        return default
    return f


def sanitize_json_numbers(obj: Any) -> Any:
    """Recursively replace any NaN/Inf floats with None for strict JSON compliance."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: sanitize_json_numbers(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_json_numbers(v) for v in obj]
    return obj


@dataclass(frozen=True)
class DailyCashPoint:
    day: date
    inflow_inr: float
    outflow_inr: float


@dataclass(frozen=True)
class InvoiceRecord:
    invoice_number: str
    direction: str  # 'receivable' | 'payable'
    counterparty_name: str
    issue_date: date
    due_date: date
    amount_inr: float
    paid_amount_inr: float = 0.0
    paid_date: Optional[date] = None
    status: str = "open"  # 'open' | 'partial' | 'paid' | 'overdue' | 'disputed'

    @property
    def outstanding_inr(self) -> float:
        return max(0.0, float(self.amount_inr) - float(self.paid_amount_inr))


@dataclass(frozen=True)
class ForecastDayPoint:
    day: date
    day_index: int
    p10_balance_inr: float
    base_balance_inr: float
    p90_balance_inr: float
    forecast_inflow_inr: float
    forecast_outflow_inr: float
    receivable_inflow_inr: float
    payable_outflow_inr: float


@dataclass(frozen=True)
class ForecastResult:
    as_of_date: date
    horizon_days: int
    model_tier: str
    haircut_applied: float
    opening_balance_inr: float
    data_coverage_days: int
    confidence_tier: str  # 'low' | 'medium' | 'high'
    high_confidence_window_days: int
    first_shortfall_day: Optional[int]
    first_shortfall_date: Optional[date]
    lowest_balance_inr: float
    lowest_balance_date: date
    snaive_risk_flag: Optional[bool]
    total_forecast_inflow_inr: float
    total_forecast_outflow_inr: float
    daily_sigma_inr: float
    daily_series: list[ForecastDayPoint]


@dataclass(frozen=True)
class HealthScoreResult:
    as_of_date: date
    score: float
    band: str  # '0-40' | '40-60' | '60-80' | '80-100'
    band_label: str  # 'critical' | 'watch' | 'stable' | 'strong'
    lowest_component: str
    lowest_component_reason: str
    components: dict[str, Optional[float]]
    raw_metrics: dict[str, Optional[float]]
    data_coverage_days: int
    is_partial: bool


@dataclass(frozen=True)
class ActionCandidate:
    rank: int
    urgency: str  # 'critical' | 'high' | 'medium' | 'low'
    category: str
    impact_inr: float
    target_date: Optional[date]
    action_title: str
    why_summary: str
    structured_payload: dict[str, Any]
    deterministic_explanation: str


@dataclass(frozen=True)
class SignalSummaryPayload:
    business_name: str
    archetype: str
    revenue_mode: str
    as_of_date: str
    opening_balance_inr: float
    health_score: float
    health_band: str
    health_band_label: str
    lowest_component: str
    lowest_component_reason: str
    data_coverage_days: int
    confidence_tier: str
    high_confidence_window_days: int
    haircut_pct: float
    first_shortfall_day: Optional[int]
    first_shortfall_date: Optional[str]
    lowest_balance_inr: float
    lowest_balance_date: str
    forecast_inflow_56d_inr: float
    forecast_outflow_56d_inr: float
    overdue_receivables_total_inr: float
    overdue_receivables_count: int
    top_overdue_customer: Optional[str]
    top_overdue_amount_inr: Optional[float]
    top_overdue_days: Optional[int]
    top_actions: list[dict[str, Any]] = field(default_factory=list)
    allowed_units: dict[str, list[float]] = field(default_factory=dict)
    allowed_dates: list[str] = field(default_factory=list)
