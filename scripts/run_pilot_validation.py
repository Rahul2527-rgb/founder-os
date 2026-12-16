"""CLI runner for the FounderOS MSME Pilot Validation Framework (Review III Sec 5.3)."""

from __future__ import annotations

import argparse
import csv
from datetime import date, timedelta
import json
from pathlib import Path
import random

from ml_engine.contracts import DailyCashPoint, InvoiceRecord
from ml_engine.pilot_validator import PilotBusinessDataset, evaluate_pilot_cohort


def _build_demo_cohort() -> list[PilotBusinessDataset]:
    """Generate a 6-business multi-archetype pilot cohort (3 daily-cash, 3 invoice-driven)."""
    end_dt = date(2026, 11, 25)
    n_days = 200
    cohort: list[PilotBusinessDataset] = []

    specs = [
        ("pilot-retail-01", "retail", "daily_cash", 25000.0, 101),
        ("pilot-retail-02", "retail", "daily_cash", 19000.0, 102),
        ("pilot-rest-01", "restaurant", "daily_cash", 22000.0, 103),
        ("pilot-svc-01", "service", "invoice_driven", 28000.0, 104),
        ("pilot-whl-01", "wholesale", "invoice_driven", 55000.0, 105),
        ("pilot-mfg-01", "manufacturing", "invoice_driven", 42000.0, 106),
    ]

    for bid, arch, mode, base_sales, seed in specs:
        rng = random.Random(seed)
        pts: list[DailyCashPoint] = []
        invs: list[InvoiceRecord] = []
        for i in range(n_days):
            cur = end_dt - timedelta(days=n_days - 1 - i)
            if mode == "daily_cash":
                inflow = round(base_sales * rng.uniform(0.75, 1.35), 2)
            else:
                inflow = round(base_sales * 6.5 * rng.uniform(0.7, 1.3), 2) if cur.day in (4, 15, 25) else 0.0

            outflow = round(base_sales * 0.65, 2)
            if cur.day == 1:
                outflow += round(base_sales * 2.1, 2)
            if cur.day == 5:
                outflow += round(base_sales * 2.5, 2)
            if cur.day == 20:
                outflow += round(base_sales * 0.9, 2)
            pts.append(DailyCashPoint(day=cur, inflow_inr=inflow, outflow_inr=outflow))

        if mode == "invoice_driven":
            invs.append(
                InvoiceRecord(
                    invoice_number=f"{bid}-INV-1",
                    direction="receivable",
                    counterparty_name="Pilot Customer A",
                    issue_date=end_dt - timedelta(days=65),
                    due_date=end_dt - timedelta(days=35),
                    amount_inr=round(base_sales * 4, 2),
                    paid_amount_inr=round(base_sales * 4, 2),
                    paid_date=end_dt - timedelta(days=27),
                    status="paid",
                )
            )
            invs.append(
                InvoiceRecord(
                    invoice_number=f"{bid}-INV-2",
                    direction="receivable",
                    counterparty_name="Pilot Customer A",
                    issue_date=end_dt - timedelta(days=35),
                    due_date=end_dt - timedelta(days=10),
                    amount_inr=round(base_sales * 3.5, 2),
                    status="overdue",
                )
            )
        cohort.append(PilotBusinessDataset(bid, arch, mode, pts, invs))
    return cohort


def _load_pilot_dir(pilot_dir: Path) -> list[PilotBusinessDataset]:
    """Load per-business CSV folders: <pilot_dir>/<biz_id>/{meta.json, transactions.csv, [invoices.csv]}."""
    cohort: list[PilotBusinessDataset] = []
    for sub in sorted(pilot_dir.iterdir()):
        if not sub.is_dir():
            continue
        meta_file = sub / "meta.json"
        tx_file = sub / "transactions.csv"
        if not (meta_file.exists() and tx_file.exists()):
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        by_day: dict[date, list[float]] = {}
        with tx_file.open("r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                dt = date.fromisoformat(row["date"].strip())
                amt = float(row["amount_inr"].replace(",", ""))
                d = row["direction"].strip().lower()
                slot = by_day.setdefault(dt, [0.0, 0.0])
                if d in ("inflow", "credit", "in"):
                    slot[0] += amt
                else:
                    slot[1] += amt
        pts = [DailyCashPoint(day=k, inflow_inr=v[0], outflow_inr=v[1]) for k, v in sorted(by_day.items())]

        invs: list[InvoiceRecord] = []
        inv_file = sub / "invoices.csv"
        if inv_file.exists():
            with inv_file.open("r", encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    invs.append(
                        InvoiceRecord(
                            invoice_number=row["invoice_number"].strip(),
                            direction=row["direction"].strip().lower(),
                            counterparty_name=row["counterparty_name"].strip(),
                            issue_date=date.fromisoformat(row["issue_date"].strip()),
                            due_date=date.fromisoformat(row["due_date"].strip()),
                            amount_inr=float(row["amount_inr"].replace(",", "")),
                            paid_amount_inr=float((row.get("paid_amount_inr") or "0").replace(",", "")),
                            paid_date=date.fromisoformat(row["paid_date"].strip()) if row.get("paid_date") else None,
                            status=(row.get("status") or "open").strip().lower(),
                        )
                    )
        cohort.append(
            PilotBusinessDataset(
                business_id=sub.name,
                archetype=meta.get("archetype", "retail"),
                revenue_mode=meta.get("revenue_mode", "daily_cash"),
                daily_points=pts,
                invoices=invs,
            )
        )
    return cohort


def main() -> None:
    parser = argparse.ArgumentParser(description="Run FounderOS MSME Pilot Validation")
    parser.add_argument("--pilot-dir", type=Path, default=None, help="Directory of consented pilot MSME folders")
    parser.add_argument("--demo-cohort", action="store_true", help="Run against 6-business multi-archetype demo cohort")
    parser.add_argument("--no-prophet", action="store_true", help="Skip Prophet and benchmark rolling baseline")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    if args.pilot_dir:
        cohort = _load_pilot_dir(args.pilot_dir)
    elif args.demo_cohort:
        cohort = _build_demo_cohort()
    else:
        raise SystemExit("Specify --pilot-dir <path> or --demo-cohort")

    report = evaluate_pilot_cohort(cohort, prefer_prophet=not args.no_prophet)
    out_json = json.dumps(report, indent=2, allow_nan=False)
    if args.out:
        args.out.write_text(out_json, encoding="utf-8")
    print(out_json)


if __name__ == "__main__":
    main()
