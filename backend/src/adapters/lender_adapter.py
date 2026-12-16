"""RBI Digital Lending Directions (2025) compliant Lending Partner Adapter."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RawLenderOffer:
    lender_name: str
    product_name: str
    sanction_amount_inr: float
    tenure_days: int
    annual_interest_rate_pct: float
    apr_pct: float
    processing_fee_inr: float
    cooling_off_days: int
    kfs_payload: dict[str, Any]
    kfs_url: str


class LenderAdapter(ABC):
    """Regulated NBFC/Bank referral interface (LSP mode: lender-paid fee only)."""

    @abstractmethod
    def request_offers(self, archetype: str, health_score: float, monthly_outflow_inr: float) -> list[RawLenderOffer]:
        """Return neutral offers sorted by APR ascending with complete Key Facts Statements."""


class MockLenderAdapter(LenderAdapter):
    """Deterministic RBI-2025 compliant mock partner offers with full KFS."""

    def request_offers(self, archetype: str, health_score: float, monthly_outflow_inr: float) -> list[RawLenderOffer]:
        base_limit = round(max(100000.0, min(1500000.0, monthly_outflow_inr * 0.75)), -3)

        offers = [
            RawLenderOffer(
                lender_name="Sahyadri MSME Finance NBFC",
                product_name="Working Capital Flexi Line",
                sanction_amount_inr=base_limit,
                tenure_days=90,
                annual_interest_rate_pct=15.5,
                apr_pct=17.2,
                processing_fee_inr=round(base_limit * 0.01, 2),
                cooling_off_days=3,
                kfs_url="https://sandbox-kfs.founderos.local/kfs/sahyadri-90d",
                kfs_payload={
                    "regulated_entity": "Sahyadri MSME Finance Ltd. (RBI Reg NBFC)",
                    "lsp_name": "FounderOS Technologies (LSP — zero borrower fee)",
                    "principal_inr": base_limit,
                    "tenure_days": 90,
                    "interest_rate_pa_pct": 15.5,
                    "apr_pct": 17.2,
                    "processing_fee_inr": round(base_limit * 0.01, 2),
                    "borrower_lsp_fee_inr": 0.0,
                    "cooling_off_period_days": 3,
                    "disbursal_mode": "Direct to borrower bank account (no LSP pooling)",
                    "grievance_officer": "nodal@sahyadricredit.example.in",
                },
            ),
            RawLenderOffer(
                lender_name="Kaveri Small Business Bank",
                product_name="Invoice & Cashflow Bridge",
                sanction_amount_inr=round(base_limit * 1.15, -3),
                tenure_days=120,
                annual_interest_rate_pct=16.25,
                apr_pct=18.4,
                processing_fee_inr=round(base_limit * 1.15 * 0.012, 2),
                cooling_off_days=5,
                kfs_url="https://sandbox-kfs.founderos.local/kfs/kaveri-120d",
                kfs_payload={
                    "regulated_entity": "Kaveri Small Business Bank Ltd. (Scheduled Bank)",
                    "lsp_name": "FounderOS Technologies (LSP — zero borrower fee)",
                    "principal_inr": round(base_limit * 1.15, -3),
                    "tenure_days": 120,
                    "interest_rate_pa_pct": 16.25,
                    "apr_pct": 18.4,
                    "processing_fee_inr": round(base_limit * 1.15 * 0.012, 2),
                    "borrower_lsp_fee_inr": 0.0,
                    "cooling_off_period_days": 5,
                    "disbursal_mode": "Direct to borrower bank account (no LSP pooling)",
                    "grievance_officer": "grievance@kaveribank.example.in",
                },
            ),
        ]
        # Neutral impartial ranking by APR ascending per RBI Digital Lending Directions 2025
        offers.sort(key=lambda o: o.apr_pct)
        return offers
