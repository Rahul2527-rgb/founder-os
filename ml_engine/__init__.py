"""FounderOS deterministic ML, forecasting, receivables, scoring, and grounding engine."""

from .actions import build_signal_summary, generate_ranked_actions
from .forecaster import run_cashflow_forecast
from .grounding import (
    GroundedExplanationResult,
    detect_response_language,
    explain_action_or_summary,
    verify_explanation_grounding,
)
from .health_score import compute_business_health_score
from .receivables import (
    compute_counterparty_delays,
    project_open_payables,
    project_open_receivables,
)

__all__ = [
    "GroundedExplanationResult",
    "build_signal_summary",
    "compute_business_health_score",
    "compute_counterparty_delays",
    "detect_response_language",
    "explain_action_or_summary",
    "generate_ranked_actions",
    "project_open_payables",
    "project_open_receivables",
    "run_cashflow_forecast",
    "verify_explanation_grounding",
]
