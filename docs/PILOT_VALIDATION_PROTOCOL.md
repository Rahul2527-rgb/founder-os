# FounderOS MSME Real-Data Pilot Validation Protocol (Review III Sec 5.3)

## 1. Pilot Cohort Target
- **Cohort Size:** 5–10 consenting Indian MSMEs (`3–5` Daily-Cash Retail/F&B + `2–5` Invoice-Driven Service/Wholesale/Manufacturing).
- **Minimum History:** 180+ days of normalized bank/UPI cash transactions (plus open/paid invoices CSV for invoice-driven businesses).

## 2. DPDP Rules 2025 Pilot Onboarding Checklist
1. Record explicit purpose-bound consent (`purpose = "cashflow_forecasting"`, 90-day expiry) in `consent_records`.
2. Strip personal customer phone numbers/emails before export; retain only counterparty business names, dates, and `INR` amounts.
3. Verify `DELETE /api/v1/businesses/{id}/data` erasure workflow with each pilot participant before onboarding.

## 3. Directory Format for Offline Backtest (`--pilot-dir`)
```text
pilot_data/
└── msme_01/
    ├── meta.json          # {"archetype": "retail", "revenue_mode": "daily_cash"}
    ├── transactions.csv   # date,direction,amount_inr,category,counterparty
    └── invoices.csv       # optional: invoice_number,direction,counterparty_name,issue_date,due_date,amount_inr,paid_amount_inr,paid_date,status
```

## 4. Executing Pilot Evaluation & Held-Out Haircut Calibration
```bash
PYTHONPATH=. python scripts/run_pilot_validation.py --pilot-dir ./pilot_data --out pilot_report.json
```
Or run on the 6-business synthetic cohort first:
```bash
PYTHONPATH=. python scripts/run_pilot_validation.py --demo-cohort --out pilot_demo_report.json
```

## 5. Pilot Promotion Gates (Before v1.1 Commercial Scale)
- **Outflow Accuracy:** Weekly outflow WAPE `<= 15%` across pilot cohort.
- **Held-Out Shortfall Detection:** Precision `>= 0.60`, False-Alarm Rate `<= 0.20` at calibrated haircut.
- **Health Score Separation:** Band `60-80+` shortfall rate strictly lower than `<60` bands.
- **Grounding Faithfulness:** `100%` numeric + unit parity pass rate and `100%` out-of-scope refusal rate.
