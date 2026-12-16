"""Account Aggregator / Partner-FIU adapter normalizing FI data to StandardFinancialEvent."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import random

from ..schemas.api import StandardFinancialEvent


class AAAdapter(ABC):
    """Regulated FIU / AA TSP boundary contract."""

    @abstractmethod
    def fetch_financial_events(
        self,
        consent_handle: str,
        as_of_date: date,
        days: int = 90,
    ) -> list[StandardFinancialEvent]:
        """Fetch consented events normalized to StandardFinancialEvent."""


class AASandboxAdapter(AAAdapter):
    """Deterministic Indian MSME Account Aggregator sandbox simulator (DEPOSIT + GST)."""

    def fetch_financial_events(
        self,
        consent_handle: str,
        as_of_date: date,
        days: int = 90,
    ) -> list[StandardFinancialEvent]:
        rng = random.Random(f"aa-sandbox-{consent_handle}-{as_of_date.isoformat()}")
        events: list[StandardFinancialEvent] = []
        start_dt = as_of_date - timedelta(days=days - 1)

        for offset in range(days):
            cur = start_dt + timedelta(days=offset)
            ts = datetime(cur.year, cur.month, cur.day, 18, 0, tzinfo=timezone.utc)

            # Daily UPI/POS settlement inflow
            inflow_amt = Decimal(str(round(rng.uniform(16000, 29000), 2)))
            events.append(
                StandardFinancialEvent(
                    event_id=f"AA-{consent_handle[:8]}-{cur.isoformat()}-IN",
                    source_system="aa_sandbox",
                    fi_type="DEPOSIT",
                    account_ref_masked="HDFC-XXXX4821",
                    event_timestamp=ts,
                    value_date=cur,
                    direction="CREDIT",
                    amount_inr=inflow_amt,
                    currency="INR",
                    narration="UPI/POS MERCHANT SETTLEMENT",
                    mode="UPI",
                    normalized_category="sales_receipt",
                    counterparty_name="UPI Settlement Pool",
                    external_txn_id=f"AA-IN-{consent_handle[:8]}-{cur.isoformat()}",
                )
            )

            # Statutory & supplier outflows
            if cur.day == 1:
                events.append(
                    StandardFinancialEvent(
                        event_id=f"AA-{consent_handle[:8]}-{cur.isoformat()}-RENT",
                        source_system="aa_sandbox",
                        fi_type="DEPOSIT",
                        account_ref_masked="HDFC-XXXX4821",
                        event_timestamp=ts,
                        value_date=cur,
                        direction="DEBIT",
                        amount_inr=Decimal("42000.00"),
                        currency="INR",
                        narration="SHOP RENT NEFT",
                        mode="NEFT",
                        normalized_category="rent",
                        counterparty_name="Commercial Landlord",
                        external_txn_id=f"AA-RENT-{consent_handle[:8]}-{cur.isoformat()}",
                    )
                )
            if cur.day == 5:
                events.append(
                    StandardFinancialEvent(
                        event_id=f"AA-{consent_handle[:8]}-{cur.isoformat()}-SAL",
                        source_system="aa_sandbox",
                        fi_type="DEPOSIT",
                        account_ref_masked="HDFC-XXXX4821",
                        event_timestamp=ts,
                        value_date=cur,
                        direction="DEBIT",
                        amount_inr=Decimal("65000.00"),
                        currency="INR",
                        narration="STAFF PAYROLL IMPS",
                        mode="IMPS",
                        normalized_category="salary",
                        counterparty_name="Staff Payroll",
                        external_txn_id=f"AA-SAL-{consent_handle[:8]}-{cur.isoformat()}",
                    )
                )
            if cur.day == 20:
                events.append(
                    StandardFinancialEvent(
                        event_id=f"AA-{consent_handle[:8]}-{cur.isoformat()}-GST",
                        source_system="aa_sandbox",
                        fi_type="GST",
                        account_ref_masked="GSTIN-27XXXX1Z5",
                        event_timestamp=ts,
                        value_date=cur,
                        direction="DEBIT",
                        amount_inr=Decimal("18500.00"),
                        currency="INR",
                        narration="GST CHALLAN PMT-06",
                        mode="NEFT",
                        normalized_category="gst",
                        counterparty_name="GSTN Portal",
                        external_txn_id=f"AA-GST-{consent_handle[:8]}-{cur.isoformat()}",
                    )
                )
            if cur.weekday() == 0:
                events.append(
                    StandardFinancialEvent(
                        event_id=f"AA-{consent_handle[:8]}-{cur.isoformat()}-SUP",
                        source_system="aa_sandbox",
                        fi_type="DEPOSIT",
                        account_ref_masked="HDFC-XXXX4821",
                        event_timestamp=ts,
                        value_date=cur,
                        direction="DEBIT",
                        amount_inr=Decimal(str(round(rng.uniform(75000, 115000), 2))),
                        currency="INR",
                        narration="WEEKLY DISTRIBUTOR STOCK PAYMENT",
                        mode="NEFT",
                        normalized_category="supplier_payment",
                        counterparty_name="Metro Wholesale Distributors",
                        external_txn_id=f"AA-SUP-{consent_handle[:8]}-{cur.isoformat()}",
                    )
                )
        return events
