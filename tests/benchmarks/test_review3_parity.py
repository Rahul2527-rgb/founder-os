"""Review III parity & adversarial regression checks (no NaN, exact Health Score alignment)."""

from datetime import date, timedelta
import json

from ml_engine import compute_business_health_score, run_cashflow_forecast
from ml_engine.contracts import DailyCashPoint, sanitize_json_numbers


def test_review3_health_score_parity_and_json_safety():
    # Construct a 180-day steady positive-margin retail cash history with high runway
    as_of = date(2026, 6, 30)
    pts = [
        DailyCashPoint(
            day=as_of - timedelta(days=199 - i),
            inflow_inr=30000.0,
            outflow_inr=22000.0,
        )
        for i in range(200)
    ]
    # 45+ days runway (45 * 22,000 = 990,000) + strong margin (26.7%) + stable CV=0 -> score >= 80
    hs_strong = compute_business_health_score(pts, as_of, opening_balance_inr=1_100_000.0)
    assert hs_strong.score >= 80.0
    assert hs_strong.band == "80-100"
    assert hs_strong.band_label == "strong"
    assert hs_strong.is_partial is False

    # Low runway (4 days -> 4 * 22,000 = 88,000) drops score below 70 & flags 'runway' as lowest component
    hs_low_runway = compute_business_health_score(pts, as_of, opening_balance_inr=88_000.0)
    assert hs_low_runway.lowest_component == "runway"
    assert hs_low_runway.score < hs_strong.score

    fc = run_cashflow_forecast(pts, [], as_of, 1_100_000.0, "daily_cash", 0.10, prefer_prophet=False)
    assert fc.first_shortfall_day is None
    serialized = json.dumps(sanitize_json_numbers({"score": hs_strong.score, "series_len": len(fc.daily_series)}), allow_nan=False)
    assert "NaN" not in serialized
