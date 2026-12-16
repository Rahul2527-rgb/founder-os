"""Unit tests for LLM numeric + exact unit parity verifier and out-of-scope refusal."""

from datetime import date, timedelta

from ml_engine import (
    build_signal_summary,
    compute_business_health_score,
    explain_action_or_summary,
    generate_ranked_actions,
    run_cashflow_forecast,
    verify_explanation_grounding,
)
from ml_engine.contracts import DailyCashPoint, InvoiceRecord


def _sample_payload():
    as_of = date(2026, 11, 25)
    pts = [DailyCashPoint(day=as_of - timedelta(days=i), inflow_inr=20000.0, outflow_inr=22000.0) for i in range(60)]
    inv = [
        InvoiceRecord(
            invoice_number="INV-10",
            direction="receivable",
            counterparty_name="Apex Traders",
            issue_date=as_of - timedelta(days=30),
            due_date=as_of - timedelta(days=10),
            amount_inr=85000.0,
            status="overdue",
        )
    ]
    fc = run_cashflow_forecast(pts, inv, as_of, 40000.0, "daily_cash", 0.10, prefer_prophet=False)
    hs = compute_business_health_score(pts, as_of, 40000.0)
    actions, overdue = generate_ranked_actions(fc, hs, pts, inv)
    return build_signal_summary("Test Mart", "retail", "daily_cash", fc, hs, actions, overdue)


def test_valid_exact_inr_explanation_passes():
    payload = _sample_payload()
    text = (
        f"Your opening cash is ₹{payload.opening_balance_inr:,.0f} and Business Health Score is "
        f"{payload.health_score:.0f} out of 100. Follow up with Apex Traders for ₹85,000 (10 days overdue). "
        f"Forecasts apply a {payload.haircut_pct:.1f}% haircut and are most reliable for {payload.high_confidence_window_days} days."
    )
    ok, violations = verify_explanation_grounding(text, payload)
    assert ok is True, f"Unexpected violations: {violations}"


def test_rejects_foreign_currency_and_unit_shorthand():
    payload = _sample_payload()
    ok_usd, v1 = verify_explanation_grounding("Your opening cash is $40,000.", payload)
    assert ok_usd is False
    assert "foreign_currency_symbol_used" in v1

    ok_lakh, v2 = verify_explanation_grounding("You have ₹0.85 lakh overdue.", payload)
    assert ok_lakh is False
    assert "ungrounded_unit_shorthand" in v2


def test_rejects_unit_mismatch_and_hallucinated_numbers():
    payload = _sample_payload()
    # 10 is in days (10 days overdue) and haircut (10.0%), NOT an INR amount of ₹10
    bad_unit = "Collect ₹10 from Apex Traders immediately."
    ok_unit, v_unit = verify_explanation_grounding(bad_unit, payload)
    assert ok_unit is False
    assert any("ungrounded_inr" in v for v in v_unit)

    # Hallucinated INR amount
    bad_num = "Your cash will drop by ₹99,999 tomorrow."
    ok_num, v_num = verify_explanation_grounding(bad_num, payload)
    assert ok_num is False
    assert any("ungrounded_inr" in v for v in v_num)


def test_llm_fallback_and_out_of_scope_refusal():
    payload = _sample_payload()

    def hallucinating_llm(_sys: str, _usr: str) -> str:
        return "You should invest ₹55,555 in Nifty 50!"

    res = explain_action_or_summary(payload, question="How is my cash?", llm_callable=hallucinating_llm)
    assert res.guardrail_status == "fallback"
    assert res.source == "deterministic_template"
    assert "55,555" not in res.text

    refused = explain_action_or_summary(payload, question="Should I buy Bitcoin or stocks?")
    assert refused.guardrail_status == "refused"
    assert "cannot provide stock market" in refused.text.lower()


def test_multi_intent_conversational_questions_answer_specifically():
    payload = _sample_payload()

    q_identity_and_action = explain_action_or_summary(
        payload,
        question="What is the name of this company? What do I have to do for that?",
    )
    assert "Test Mart" in q_identity_and_action.text
    assert "Apex Traders" in q_identity_and_action.text
    assert q_identity_and_action.guardrail_status == "passed"

    q_flows = explain_action_or_summary(payload, question="What are my 56-day inflows and outflows?")
    assert "haircut" in q_flows.text.lower()
    assert "outflows" in q_flows.text.lower()

    q_greet = explain_action_or_summary(payload, question="Hello")
    assert "Test Mart" in q_greet.text
    assert q_identity_and_action.text != q_flows.text != q_greet.text


def test_five_year_growth_and_hindi_bilingual_grounding():
    payload = _sample_payload()

    en_growth = explain_action_or_summary(
        payload,
        question="What is the name of this company and how can we grow this company in upcoming 5 years?",
    )
    assert "Test Mart" in en_growth.text
    assert "Years 1–2" in en_growth.text and "Years 3–5" in en_growth.text
    assert en_growth.guardrail_status == "passed"
    ok_en, v_en = verify_explanation_grounding(en_growth.text, payload)
    assert ok_en is True, f"EN growth grounding failed: {v_en}"

    hi_growth = explain_action_or_summary(
        payload,
        question="मेरी कंपनी का नाम क्या है और हम अगले 5 साल में कैसे ग्रो कर सकते हैं?",
    )
    assert hi_growth.detected_language == "hi"
    assert "Test Mart" in hi_growth.text
    assert "साल" in hi_growth.text
    assert hi_growth.guardrail_status == "passed"
    ok_hi, v_hi = verify_explanation_grounding(hi_growth.text, payload)
    assert ok_hi is True, f"HI growth grounding failed: {v_hi}"

    hinglish_cash = explain_action_or_summary(
        payload,
        question="Meri company ka naam kya hai aur kitna bakaya paisa lena hai?",
    )
    assert hinglish_cash.detected_language == "hi"
    assert "Test Mart" in hinglish_cash.text
    assert "Apex Traders" in hinglish_cash.text
    ok_hg, v_hg = verify_explanation_grounding(hinglish_cash.text, payload)
    assert ok_hg is True, f"Hinglish grounding failed: {v_hg}"

    hi_refused = explain_action_or_summary(payload, question="क्या मुझे बिटकॉइन या शेयर बाजार में पैसा लगाना चाहिए?")
    assert hi_refused.detected_language == "hi"
    assert hi_refused.guardrail_status == "refused"
