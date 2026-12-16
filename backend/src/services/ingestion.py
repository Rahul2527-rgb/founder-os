"""Idempotent CSV, StandardFinancialEvent, and sample MSME data ingestion."""

from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
import io
import math
import random
from typing import Any, Iterable, Optional
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db.models import Business, CashTransaction, IngestionBatch, Invoice
from ..schemas.api import IngestionResultResponse, StandardFinancialEvent


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _tx_dedup_hash(
    tx_date: date,
    direction: str,
    amount_inr: float,
    category: str,
    counterparty: Optional[str],
    external_ref: Optional[str],
    row_occurrence: int = 0,
) -> str:
    key = "|".join(
        [
            tx_date.isoformat(),
            direction,
            f"{amount_inr:.2f}",
            category.strip().lower(),
            (counterparty or "").strip().lower(),
            (external_ref or "").strip(),
            str(row_occurrence),
        ]
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _check_existing_batch(
    db: Session,
    business_id: UUID,
    idempotency_key: str,
    source_type: str,
    payload_sha256: str,
) -> Optional[IngestionBatch]:
    existing = (
        db.query(IngestionBatch)
        .filter(
            IngestionBatch.business_id == business_id,
            (IngestionBatch.idempotency_key == idempotency_key)
            | ((IngestionBatch.source_type == source_type) & (IngestionBatch.payload_sha256 == payload_sha256)),
        )
        .first()
    )
    return existing


def ingest_transactions_csv(
    db: Session,
    business: Business,
    csv_bytes: bytes,
    idempotency_key: Optional[str] = None,
) -> IngestionResultResponse:
    """Parse and ingest normalized bank/UPI cash transactions idempotently."""
    payload_hash = _sha256_bytes(csv_bytes)
    idem_key = idempotency_key or f"sha256:{payload_hash}"

    replay = _check_existing_batch(db, business.id, idem_key, "csv_tx", payload_hash)
    if replay is not None:
        return IngestionResultResponse(
            batch_id=replay.id,
            idempotent_replay=True,
            inserted=replay.inserted_count,
            skipped_duplicates=replay.skipped_count,
            rejected=replay.rejected_count,
            rejected_rows=[],
        )

    batch = IngestionBatch(
        business_id=business.id,
        idempotency_key=idem_key,
        source_type="csv_tx",
        payload_sha256=payload_hash,
        status="pending",
    )
    db.add(batch)
    db.flush()

    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    required_cols = {"date", "direction", "amount_inr"}
    if not reader.fieldnames or not required_cols.issubset({c.strip().lower() for c in reader.fieldnames}):
        batch.status = "failed"
        batch.rejected_count = 1
        db.commit()
        return IngestionResultResponse(
            batch_id=batch.id,
            idempotent_replay=False,
            inserted=0,
            skipped_duplicates=0,
            rejected=1,
            rejected_rows=[{"row": 0, "reason": "Missing required columns: date, direction, amount_inr"}],
        )

    inserted = 0
    skipped = 0
    rejected_rows: list[dict[str, Any]] = []
    seen_in_file: dict[str, int] = {}

    for idx, raw_row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        try:
            tx_dt = date.fromisoformat(row["date"])
            direction = row["direction"].lower()
            if direction in ("credit", "in", "inflow"):
                direction = "inflow"
            elif direction in ("debit", "out", "outflow"):
                direction = "outflow"
            else:
                raise ValueError(f"Invalid direction '{row['direction']}'")

            amt = float(row["amount_inr"].replace(",", ""))
            if not math.isfinite(amt) or amt <= 0:
                raise ValueError("amount_inr must be a positive finite number")

            category = row.get("category") or ("sales_receipt" if direction == "inflow" else "other")
            counterparty = row.get("counterparty") or None
            external_ref = row.get("external_ref") or None
            mode = (row.get("mode") or "OTHER").upper()

            base_sig = f"{tx_dt.isoformat()}|{direction}|{amt:.2f}|{category}|{counterparty or ''}|{external_ref or ''}"
            occ = seen_in_file.get(base_sig, 0)
            seen_in_file[base_sig] = occ + 1
            d_hash = _tx_dedup_hash(tx_dt, direction, amt, category, counterparty, external_ref, occ)

            nested = db.begin_nested()
            try:
                tx = CashTransaction(
                    business_id=business.id,
                    batch_id=batch.id,
                    tx_date=tx_dt,
                    direction=direction,
                    amount_inr=round(amt, 2),
                    currency="INR",
                    category=category[:48],
                    mode=mode[:24],
                    fi_type="DEPOSIT",
                    counterparty=counterparty[:255] if counterparty else None,
                    source="csv",
                    external_ref=external_ref[:128] if external_ref else None,
                    dedup_hash=d_hash,
                )
                db.add(tx)
                db.flush()
                nested.commit()
                inserted += 1
            except IntegrityError:
                nested.rollback()
                skipped += 1
        except Exception as exc:
            rejected_rows.append({"row": idx, "reason": str(exc)})

    batch.inserted_count = inserted
    batch.skipped_count = skipped
    batch.rejected_count = len(rejected_rows)
    batch.status = "completed"
    db.commit()

    return IngestionResultResponse(
        batch_id=batch.id,
        idempotent_replay=False,
        inserted=inserted,
        skipped_duplicates=skipped,
        rejected=len(rejected_rows),
        rejected_rows=rejected_rows[:50],
    )


def ingest_invoices_csv(
    db: Session,
    business: Business,
    csv_bytes: bytes,
    idempotency_key: Optional[str] = None,
) -> IngestionResultResponse:
    """Parse and ingest receivables/payables invoice ledger CSV idempotently."""
    payload_hash = _sha256_bytes(csv_bytes)
    idem_key = idempotency_key or f"sha256:{payload_hash}"

    replay = _check_existing_batch(db, business.id, idem_key, "csv_invoice", payload_hash)
    if replay is not None:
        return IngestionResultResponse(
            batch_id=replay.id,
            idempotent_replay=True,
            inserted=replay.inserted_count,
            skipped_duplicates=replay.skipped_count,
            rejected=replay.rejected_count,
            rejected_rows=[],
        )

    batch = IngestionBatch(
        business_id=business.id,
        idempotency_key=idem_key,
        source_type="csv_invoice",
        payload_sha256=payload_hash,
        status="pending",
    )
    db.add(batch)
    db.flush()

    text = csv_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    required_cols = {"invoice_number", "direction", "counterparty_name", "issue_date", "due_date", "amount_inr"}
    if not reader.fieldnames or not required_cols.issubset({c.strip().lower() for c in reader.fieldnames}):
        batch.status = "failed"
        batch.rejected_count = 1
        db.commit()
        return IngestionResultResponse(
            batch_id=batch.id,
            idempotent_replay=False,
            inserted=0,
            skipped_duplicates=0,
            rejected=1,
            rejected_rows=[{"row": 0, "reason": f"Missing required columns: {sorted(required_cols)}"}],
        )

    inserted = 0
    skipped = 0
    rejected_rows: list[dict[str, Any]] = []

    for idx, raw_row in enumerate(reader, start=2):
        row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        try:
            inv_num = row["invoice_number"]
            if not inv_num:
                raise ValueError("Empty invoice_number")
            direction = row["direction"].lower()
            if direction not in ("receivable", "payable"):
                raise ValueError("direction must be 'receivable' or 'payable'")
            party = row["counterparty_name"]
            if not party:
                raise ValueError("Empty counterparty_name")
            issue_dt = date.fromisoformat(row["issue_date"])
            due_dt = date.fromisoformat(row["due_date"])
            amt = float(row["amount_inr"].replace(",", ""))
            paid_amt = float((row.get("paid_amount_inr") or "0").replace(",", ""))
            if not (math.isfinite(amt) and amt > 0 and math.isfinite(paid_amt) and 0 <= paid_amt <= amt):
                raise ValueError("Invalid invoice amount or paid_amount")
            paid_dt = date.fromisoformat(row["paid_date"]) if row.get("paid_date") else None
            status = (row.get("status") or ("paid" if paid_amt >= amt else "open")).lower()
            if status not in ("open", "partial", "paid", "overdue", "disputed"):
                raise ValueError(f"Invalid invoice status '{status}'")

            nested = db.begin_nested()
            try:
                inv = Invoice(
                    business_id=business.id,
                    batch_id=batch.id,
                    invoice_number=inv_num[:128],
                    direction=direction,
                    counterparty_name=party[:255],
                    issue_date=issue_dt,
                    due_date=due_dt,
                    amount_inr=round(amt, 2),
                    paid_amount_inr=round(paid_amt, 2),
                    paid_date=paid_dt,
                    status=status,
                )
                db.add(inv)
                db.flush()
                nested.commit()
                inserted += 1
            except IntegrityError:
                nested.rollback()
                skipped += 1
        except Exception as exc:
            rejected_rows.append({"row": idx, "reason": str(exc)})

    batch.inserted_count = inserted
    batch.skipped_count = skipped
    batch.rejected_count = len(rejected_rows)
    batch.status = "completed"
    db.commit()

    return IngestionResultResponse(
        batch_id=batch.id,
        idempotent_replay=False,
        inserted=inserted,
        skipped_duplicates=skipped,
        rejected=len(rejected_rows),
        rejected_rows=rejected_rows[:50],
    )


def ingest_financial_events(
    db: Session,
    business: Business,
    events: Iterable[StandardFinancialEvent],
    source_type: str = "aa_sandbox",
    idempotency_key: Optional[str] = None,
) -> IngestionResultResponse:
    """Ingest canonical AA StandardFinancialEvent items with external_ref uniqueness."""
    ev_list = list(events)
    raw_sig = "|".join(f"{e.event_id}:{e.value_date.isoformat()}:{e.amount_inr}" for e in ev_list).encode("utf-8")
    payload_hash = _sha256_bytes(raw_sig)
    idem_key = idempotency_key or f"{source_type}:{payload_hash}"

    replay = _check_existing_batch(db, business.id, idem_key, source_type, payload_hash)
    if replay is not None:
        return IngestionResultResponse(
            batch_id=replay.id,
            idempotent_replay=True,
            inserted=replay.inserted_count,
            skipped_duplicates=replay.skipped_count,
            rejected=replay.rejected_count,
            rejected_rows=[],
        )

    batch = IngestionBatch(
        business_id=business.id,
        idempotency_key=idem_key,
        source_type=source_type,
        payload_sha256=payload_hash,
        status="pending",
    )
    db.add(batch)
    db.flush()

    inserted = 0
    skipped = 0
    source_label = "aa_sandbox" if source_type == "aa_sandbox" else "partner_fiu"

    for ev in ev_list:
        direction = "inflow" if ev.direction == "CREDIT" else "outflow"
        amt = float(ev.amount_inr)
        d_hash = _tx_dedup_hash(
            ev.value_date,
            direction,
            amt,
            ev.normalized_category,
            ev.counterparty_name,
            ev.external_txn_id or ev.event_id,
            0,
        )
        nested = db.begin_nested()
        try:
            tx = CashTransaction(
                business_id=business.id,
                batch_id=batch.id,
                tx_date=ev.value_date,
                direction=direction,
                amount_inr=round(amt, 2),
                currency=ev.currency,
                category=ev.normalized_category,
                mode=ev.mode,
                fi_type=ev.fi_type,
                counterparty=ev.counterparty_name,
                source=source_label,
                external_ref=ev.external_txn_id or ev.event_id,
                dedup_hash=d_hash,
            )
            db.add(tx)
            db.flush()
            nested.commit()
            inserted += 1
        except IntegrityError:
            nested.rollback()
            skipped += 1

    batch.inserted_count = inserted
    batch.skipped_count = skipped
    batch.rejected_count = 0
    batch.status = "completed"
    db.commit()

    return IngestionResultResponse(
        batch_id=batch.id,
        idempotent_replay=False,
        inserted=inserted,
        skipped_duplicates=skipped,
        rejected=0,
        rejected_rows=[],
    )


def load_sample_dataset(
    db: Session,
    business: Business,
    preset: str = "retail_daily",
    as_of_date: Optional[date] = None,
) -> IngestionResultResponse:
    """Seed deterministic 220-day Indian MSME dataset matching Review III archetypes."""
    end_dt = as_of_date or business.balance_as_of or date.today()
    idem_key = f"sample:{preset}:{end_dt.isoformat()}"
    payload_hash = _sha256_bytes(idem_key.encode("utf-8"))

    replay = _check_existing_batch(db, business.id, idem_key, "sample", payload_hash)
    if replay is not None:
        return IngestionResultResponse(
            batch_id=replay.id,
            idempotent_replay=True,
            inserted=replay.inserted_count,
            skipped_duplicates=replay.skipped_count,
            rejected=0,
            rejected_rows=[],
        )

    batch = IngestionBatch(
        business_id=business.id,
        idempotency_key=idem_key,
        source_type="sample",
        payload_sha256=payload_hash,
        status="pending",
    )
    db.add(batch)
    db.flush()

    rng = random.Random(2026 if preset == "retail_daily" else 2027)
    n_days = 220
    start_dt = end_dt - timedelta(days=n_days - 1)
    inserted = 0
    skipped = 0

    if preset == "retail_daily":
        business.archetype = "retail"
        business.revenue_mode = "daily_cash"
        business.opening_balance_inr = 79752.0
        business.balance_as_of = end_dt
        dow_weights = [0.85, 0.80, 0.85, 0.90, 1.00, 1.30, 1.50]

        for i in range(n_days):
            cur = start_dt + timedelta(days=i)
            inflow_amt = round(25000.0 * dow_weights[cur.weekday()] * rng.lognormvariate(0, 0.18), 2)
            rows_today = [
                ("inflow", inflow_amt, "sales_receipt", "Daily UPI & Cash POS", f"SMP-IN-{cur.isoformat()}"),
            ]
            if cur.weekday() == 0:
                rows_today.append(("outflow", round(rng.uniform(112000, 132000), 2), "supplier_payment", "Metro Wholesale", f"SMP-SUP-{cur.isoformat()}"))
            if cur.day == 1:
                rows_today.append(("outflow", 45000.0, "rent", "Shop Landlord", f"SMP-RENT-{cur.isoformat()}"))
                rows_today.append(("outflow", 58000.0, "salary", "Store Staff", f"SMP-SAL-{cur.isoformat()}"))
            if cur.day == 10:
                rows_today.append(("outflow", 11500.0, "utilities", "DISCOM & Fiber", f"SMP-UTL-{cur.isoformat()}"))
            if cur.day == 15:
                rows_today.append(("outflow", 18000.0, "emi", "Equipment Loan EMI", f"SMP-EMI-{cur.isoformat()}"))
            if cur.day == 20:
                rows_today.append(("outflow", 22500.0, "gst", "GSTN Portal", f"SMP-GST-{cur.isoformat()}"))

            for direction, amt, cat, party, ext in rows_today:
                d_hash = _tx_dedup_hash(cur, direction, amt, cat, party, ext, 0)
                nested = db.begin_nested()
                try:
                    db.add(
                        CashTransaction(
                            business_id=business.id,
                            batch_id=batch.id,
                            tx_date=cur,
                            direction=direction,
                            amount_inr=amt,
                            category=cat,
                            mode="UPI" if direction == "inflow" else "NEFT",
                            fi_type="DEPOSIT",
                            counterparty=party,
                            source="sample",
                            external_ref=ext,
                            dedup_hash=d_hash,
                        )
                    )
                    db.flush()
                    nested.commit()
                    inserted += 1
                except IntegrityError:
                    nested.rollback()
                    skipped += 1
    else:
        business.archetype = "service"
        business.revenue_mode = "invoice_driven"
        business.opening_balance_inr = 115000.0
        business.balance_as_of = end_dt

        for i in range(n_days):
            cur = start_dt + timedelta(days=i)
            rows_today = []
            if cur.day in (4, 14, 24):
                rows_today.append(("inflow", round(rng.uniform(140000, 230000), 2), "invoice_settlement", "Enterprise Retainer Client", f"SMP-SVC-IN-{cur.isoformat()}"))
            if cur.day == 1:
                rows_today.append(("outflow", 55000.0, "rent", "Office Space", f"SMP-SVC-RENT-{cur.isoformat()}"))
            if cur.day == 5:
                rows_today.append(("outflow", 210000.0, "salary", "Agency Team Payroll", f"SMP-SVC-SAL-{cur.isoformat()}"))
            if cur.day == 10:
                rows_today.append(("outflow", 18000.0, "utilities", "Cloud & Utilities", f"SMP-SVC-UTL-{cur.isoformat()}"))
            if cur.day == 20:
                rows_today.append(("outflow", 24000.0, "gst", "GSTN Portal", f"SMP-SVC-GST-{cur.isoformat()}"))

            for direction, amt, cat, party, ext in rows_today:
                d_hash = _tx_dedup_hash(cur, direction, amt, cat, party, ext, 0)
                nested = db.begin_nested()
                try:
                    db.add(
                        CashTransaction(
                            business_id=business.id,
                            batch_id=batch.id,
                            tx_date=cur,
                            direction=direction,
                            amount_inr=amt,
                            category=cat,
                            mode="NEFT",
                            fi_type="DEPOSIT",
                            counterparty=party,
                            source="sample",
                            external_ref=ext,
                            dedup_hash=d_hash,
                        )
                    )
                    db.flush()
                    nested.commit()
                    inserted += 1
                except IntegrityError:
                    nested.rollback()
                    skipped += 1

        # Seed historical paid + open + overdue invoices
        sample_invoices = [
            ("INV-2026-101", "receivable", "Apex Retail Pvt Ltd", end_dt - timedelta(days=60), end_dt - timedelta(days=30), 185000.0, 185000.0, end_dt - timedelta(days=20), "paid"),
            ("INV-2026-102", "receivable", "Apex Retail Pvt Ltd", end_dt - timedelta(days=35), end_dt - timedelta(days=12), 145000.0, 0.0, None, "overdue"),
            ("INV-2026-103", "receivable", "Bengaluru Logistics Co", end_dt - timedelta(days=25), end_dt - timedelta(days=5), 92000.0, 0.0, None, "overdue"),
            ("INV-2026-104", "receivable", "Horizon Pharma LLP", end_dt - timedelta(days=10), end_dt + timedelta(days=10), 160000.0, 0.0, None, "open"),
            ("INV-2026-P01", "payable", "Cloud Infrastructure Vendor", end_dt - timedelta(days=5), end_dt + timedelta(days=8), 48000.0, 0.0, None, "open"),
        ]
        for num, dr, party, iss, due, amt, paid, pdt, st in sample_invoices:
            nested = db.begin_nested()
            try:
                db.add(
                    Invoice(
                        business_id=business.id,
                        batch_id=batch.id,
                        invoice_number=num,
                        direction=dr,
                        counterparty_name=party,
                        issue_date=iss,
                        due_date=due,
                        amount_inr=amt,
                        paid_amount_inr=paid,
                        paid_date=pdt,
                        status=st,
                    )
                )
                db.flush()
                nested.commit()
                inserted += 1
            except IntegrityError:
                nested.rollback()
                skipped += 1

    batch.inserted_count = inserted
    batch.skipped_count = skipped
    batch.status = "completed"
    db.commit()

    return IngestionResultResponse(
        batch_id=batch.id,
        idempotent_replay=False,
        inserted=inserted,
        skipped_duplicates=skipped,
        rejected=0,
        rejected_rows=[],
    )
