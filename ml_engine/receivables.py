"""Receivables & Payables aging and expected-collection modeling for invoice-driven MSMEs.

Addresses Review III Section 4.2 / 4.7 finding: transaction history alone yields 27%-68% WAPE
for wholesale, service, and manufacturing businesses; an explicit receivables ledger is required.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import statistics
from typing import Iterable

from .contracts import InvoiceRecord


DEFAULT_COLLECTION_DELAY_DAYS = 10
MAX_DELAY_CLIP_DAYS = 45


@dataclass(frozen=True)
class OverdueReceivableInsight:
    invoice_number: str
    counterparty_name: str
    outstanding_inr: float
    due_date: date
    days_overdue: int
    expected_collection_date: date
    collection_probability: float


def compute_counterparty_delays(
    invoices: Iterable[InvoiceRecord],
    default_delay: int = DEFAULT_COLLECTION_DELAY_DAYS,
) -> dict[str, int]:
    """Learn median days-past-due per counterparty from paid receivable invoices."""
    by_party: dict[str, list[int]] = defaultdict(list)
    all_delays: list[int] = []

    for inv in invoices:
        if inv.direction != "receivable" or inv.status != "paid" or inv.paid_date is None:
            continue
        delay = max(0, min(MAX_DELAY_CLIP_DAYS, (inv.paid_date - inv.due_date).days))
        key = inv.counterparty_name.strip().lower()
        by_party[key].append(delay)
        all_delays.append(delay)

    global_delay = int(round(statistics.median(all_delays))) if all_delays else default_delay
    result: dict[str, int] = {"__global__": global_delay}
    for party, delays in by_party.items():
        result[party] = int(round(statistics.median(delays)))
    return result


def _collection_weight(days_overdue: int) -> float:
    if days_overdue <= 0:
        return 0.90
    if days_overdue <= 30:
        return 0.75
    if days_overdue <= 60:
        return 0.50
    return 0.25


def project_open_receivables(
    invoices: Iterable[InvoiceRecord],
    as_of_date: date,
    horizon_days: int = 56,
) -> tuple[dict[date, float], list[OverdueReceivableInsight]]:
    """Project expected cash collections from open/partial/overdue receivable invoices."""
    inv_list = list(invoices)
    delays = compute_counterparty_delays(inv_list)
    global_delay = delays.get("__global__", DEFAULT_COLLECTION_DELAY_DAYS)

    daily_expected: dict[date, float] = {}
    overdue_insights: list[OverdueReceivableInsight] = []
    horizon_end = as_of_date + timedelta(days=horizon_days)

    for inv in inv_list:
        if inv.direction != "receivable":
            continue
        if inv.status in ("paid", "disputed"):
            continue
        outstanding = inv.outstanding_inr
        if outstanding <= 0:
            continue

        days_overdue = max(0, (as_of_date - inv.due_date).days)
        party_key = inv.counterparty_name.strip().lower()
        est_delay = delays.get(party_key, global_delay)

        if days_overdue > 0:
            # Already overdue: assume collection window of 5..14 days after follow-up
            expected_dt = as_of_date + timedelta(days=min(14, max(3, est_delay // 2 + 2)))
        else:
            expected_dt = max(as_of_date + timedelta(days=1), inv.due_date + timedelta(days=est_delay))

        weight = _collection_weight(days_overdue)
        if days_overdue > 0:
            overdue_insights.append(
                OverdueReceivableInsight(
                    invoice_number=inv.invoice_number,
                    counterparty_name=inv.counterparty_name,
                    outstanding_inr=round(outstanding, 2),
                    due_date=inv.due_date,
                    days_overdue=days_overdue,
                    expected_collection_date=expected_dt,
                    collection_probability=weight,
                )
            )

        if as_of_date < expected_dt <= horizon_end:
            daily_expected[expected_dt] = daily_expected.get(expected_dt, 0.0) + outstanding * weight

    overdue_insights.sort(key=lambda x: (x.outstanding_inr * (1 + x.days_overdue / 30.0)), reverse=True)
    return daily_expected, overdue_insights


def project_open_payables(
    invoices: Iterable[InvoiceRecord],
    as_of_date: date,
    horizon_days: int = 56,
) -> dict[date, float]:
    """Schedule unpaid payable invoices due within the forecast horizon."""
    daily_payables: dict[date, float] = {}
    horizon_end = as_of_date + timedelta(days=horizon_days)

    for inv in invoices:
        if inv.direction != "payable":
            continue
        if inv.status in ("paid", "disputed"):
            continue
        outstanding = inv.outstanding_inr
        if outstanding <= 0:
            continue
        target_dt = max(as_of_date + timedelta(days=1), inv.due_date)
        if as_of_date < target_dt <= horizon_end:
            daily_payables[target_dt] = daily_payables.get(target_dt, 0.0) + outstanding

    return daily_payables
