"""Unit tests for the MSME Pilot Validation Harness (Review III Section 5.3)."""

import json

from ml_engine.pilot_validator import evaluate_pilot_cohort
from scripts.run_pilot_validation import _build_demo_cohort


def test_pilot_validation_cohort_and_heldout_calibration():
    cohort = _build_demo_cohort()
    report = evaluate_pilot_cohort(cohort, horizon_days=28, n_folds=3, fold_step_days=14, prefer_prophet=False)

    assert report["n_businesses"] == 6
    assert report["n_folds_total"] == 18
    assert report["n_folds_heldout"] == 6
    assert 0.0 <= report["calibrated_inflow_haircut"] <= 0.30
    assert report["grounding_audit"]["explanation_pass_rate"] == 1.0
    assert report["grounding_audit"]["out_of_scope_refusal_rate"] == 1.0

    # Strict zero-NaN JSON verification
    serialized = json.dumps(report, allow_nan=False)
    assert "NaN" not in serialized
