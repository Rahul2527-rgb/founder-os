"""Strict Pydantic v2 API contracts and standardized AA Financial Event schema."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import math
from typing import Annotated, Any, Literal, Optional
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _validate_finite_float(v: float) -> float:
    if not math.isfinite(v):
        raise ValueError("Non-finite float (NaN/Inf) is forbidden in FounderOS JSON contracts")
    return v


FiniteFloat = Annotated[float, AfterValidator(_validate_finite_float)]


class StandardFinancialEvent(BaseModel):
    """Canonical Account Aggregator / Bank / GST / Invoice normalized event schema (v1)."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(..., min_length=1, max_length=128)
    source_system: Literal["aa_fiu_partner", "aa_sandbox", "csv_bank", "csv_invoice", "sample"]
    fi_type: Literal["DEPOSIT", "GST", "INVOICE"] = "DEPOSIT"
    account_ref_masked: str = Field(default="XXXX0000", max_length=64)
    event_timestamp: datetime
    value_date: date
    direction: Literal["CREDIT", "DEBIT"]
    amount_inr: Decimal = Field(..., gt=0)
    currency: Literal["INR"] = "INR"
    narration: str = Field(default="", max_length=500)
    mode: Literal["UPI", "NEFT", "IMPS", "CASH", "CARD", "CHEQUE", "INVOICE", "OTHER"] = "OTHER"
    normalized_category: str = Field(default="other", max_length=48)
    counterparty_name: Optional[str] = Field(default=None, max_length=255)
    external_txn_id: Optional[str] = Field(default=None, max_length=128)


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=32)


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user_id: UUID
    email: str
    full_name: str


class BusinessCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    archetype: Literal["retail", "restaurant", "wholesale", "service", "manufacturing"]
    revenue_mode: Optional[Literal["daily_cash", "invoice_driven", "hybrid"]] = None
    opening_balance_inr: FiniteFloat = Field(default=0.0)
    balance_as_of: Optional[date] = None
    inflow_haircut: FiniteFloat = Field(default=0.10, ge=0.0, le=0.30)
    overdraft_limit_inr: FiniteFloat = Field(default=0.0, ge=0.0)


class BusinessUpdateRequest(BaseModel):
    opening_balance_inr: Optional[FiniteFloat] = None
    balance_as_of: Optional[date] = None
    inflow_haircut: Optional[FiniteFloat] = Field(default=None, ge=0.0, le=0.30)
    overdraft_limit_inr: Optional[FiniteFloat] = Field(default=None, ge=0.0)
    revenue_mode: Optional[Literal["daily_cash", "invoice_driven", "hybrid"]] = None


class BusinessResponse(BaseModel):
    id: UUID
    name: str
    archetype: str
    revenue_mode: str
    opening_balance_inr: FiniteFloat
    balance_as_of: date
    inflow_haircut: FiniteFloat
    overdraft_limit_inr: FiniteFloat
    created_at: datetime


class ConsentCreateRequest(BaseModel):
    source_type: Literal["csv_upload", "aa_sandbox", "partner_fiu_aa", "sample"]
    purpose: Literal["cashflow_forecasting", "health_scoring", "lending_referral"]
    scope_fi_types: list[Literal["DEPOSIT", "GST", "INVOICE"]] = Field(default_factory=lambda: ["DEPOSIT", "INVOICE"])
    duration_days: int = Field(default=90, ge=1, le=365)
    partner_fiu_id: Optional[str] = None


class ConsentResponse(BaseModel):
    id: UUID
    business_id: UUID
    source_type: str
    purpose: str
    scope_fi_types: list[str]
    status: str
    partner_fiu_id: Optional[str]
    aa_consent_handle: Optional[str]
    granted_at: datetime
    expires_at: datetime
    revoked_at: Optional[datetime]


class IngestionResultResponse(BaseModel):
    batch_id: UUID
    idempotent_replay: bool
    inserted: int
    skipped_duplicates: int
    rejected: int
    rejected_rows: list[dict[str, Any]]


class SampleIngestRequest(BaseModel):
    preset: Literal["retail_daily", "service_invoiced"] = "retail_daily"


class ForecastDayResponse(BaseModel):
    date: date
    day_index: int
    p10_balance_inr: FiniteFloat
    base_balance_inr: FiniteFloat
    p90_balance_inr: FiniteFloat
    forecast_inflow_inr: FiniteFloat
    forecast_outflow_inr: FiniteFloat
    receivable_inflow_inr: FiniteFloat
    payable_outflow_inr: FiniteFloat


class ActionResponse(BaseModel):
    id: UUID
    rank: int
    urgency: str
    category: str
    impact_inr: FiniteFloat
    target_date: Optional[date]
    action_title: str
    why_summary: str
    grounded_explanation: str
    explanation_source: str
    status: str


class ActionStatusUpdateRequest(BaseModel):
    status: Literal["open", "completed", "dismissed"]


class DashboardResponse(BaseModel):
    business: BusinessResponse
    as_of_date: date
    model_tier: str
    confidence_tier: str
    high_confidence_window_days: int
    data_coverage_days: int
    haircut_applied: FiniteFloat
    first_shortfall_day: Optional[int]
    first_shortfall_date: Optional[date]
    lowest_balance_inr: FiniteFloat
    lowest_balance_date: date
    snaive_risk_flag: Optional[bool]
    health_score: FiniteFloat
    health_band: str
    health_band_label: str
    lowest_component: str
    lowest_component_reason: str
    components: dict[str, Optional[FiniteFloat]]
    raw_metrics: dict[str, Optional[FiniteFloat]]
    is_partial_score: bool
    daily_series: list[ForecastDayResponse]
    actions: list[ActionResponse]
    disclaimer: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=1000)
    language: Literal["auto", "hi", "en"] = "auto"
    voice_gender: Literal["female", "male"] = "female"
    include_audio: bool = False
    session_id: Optional[UUID] = None


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2500)
    language: Literal["auto", "hi", "en"] = "auto"
    voice_gender: Literal["female", "male"] = "female"


class ChatResponse(BaseModel):
    answer: str
    transcript: Optional[str] = None
    citations: list[str]
    guardrail_status: Literal["passed", "fallback", "refused"]
    source: str
    detected_language: str = "en"
    audio_base64: Optional[str] = None
    audio_mime: Optional[str] = None
    session_id: Optional[UUID] = None
    session_title: Optional[str] = None
    session_purpose: Optional[str] = None


class ChatHistoryItem(BaseModel):
    id: UUID
    session_id: Optional[UUID] = None
    role: Literal["user", "assistant"]
    content: str
    citations: list[str] = []
    guardrail_status: Literal["passed", "fallback", "refused"] = "passed"
    detected_language: str = "en"
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    business_id: UUID
    session_id: Optional[UUID] = None
    total_count: int
    messages: list[ChatHistoryItem]


class ChatSessionItem(BaseModel):
    id: UUID
    title: str
    purpose: str
    message_count: int
    preview: str
    created_at: datetime
    updated_at: datetime


class ChatSessionListResponse(BaseModel):
    business_id: UUID
    total_count: int
    sessions: list[ChatSessionItem]


class NotificationPreferenceRequest(BaseModel):
    whatsapp_number: Optional[str] = Field(default=None, max_length=24)
    daily_whatsapp_enabled: bool = True
    report_time_ist: str = Field(default="20:00", max_length=8)
    language: Literal["en", "hi"] = "en"


class NotificationPreferenceResponse(BaseModel):
    business_id: UUID
    whatsapp_number: Optional[str] = None
    daily_whatsapp_enabled: bool
    report_time_ist: str
    language: str
    updated_at: datetime


class NotificationLogItem(BaseModel):
    id: UUID
    channel: str
    title: str
    summary_text: str
    trend_markers: dict[str, Any] = {}
    delivery_status: str
    created_at: datetime


class NotificationsOverviewResponse(BaseModel):
    business_id: UUID
    business_name: str
    unread_count: int
    preference: NotificationPreferenceResponse
    trend_markers: dict[str, Any]
    report_preview: str
    wa_me_url: str
    logs: list[NotificationLogItem]


class WhatsAppDispatchResponse(BaseModel):
    log_id: UUID
    delivery_status: str
    report_text: str
    wa_me_url: str
    trend_markers: dict[str, Any]


class AppReleaseCreateRequest(BaseModel):
    version: str = Field(..., min_length=3, max_length=32)
    title: str = Field(..., min_length=3, max_length=160)
    release_type: Literal["monthly", "market_update", "hotfix"] = "monthly"
    status: Literal["published", "staged", "archived"] = "published"
    changelog: str = Field(..., min_length=5, max_length=3000)
    feature_flags: dict[str, bool] = Field(default_factory=dict)


class AppReleaseUpdateRequest(BaseModel):
    status: Optional[Literal["published", "staged", "archived"]] = None
    changelog: Optional[str] = Field(default=None, max_length=3000)
    feature_flags: Optional[dict[str, bool]] = None


class AppReleaseResponse(BaseModel):
    id: UUID
    version: str
    title: str
    release_type: str
    status: str
    changelog: str
    feature_flags: dict[str, bool]
    created_by: str
    published_at: datetime


class ReferralEligibilityResponse(BaseModel):
    eligible: bool
    health_score: FiniteFloat
    health_band: str
    shortfall_predicted: bool
    data_coverage_days: int
    reasons: list[str]


class ReferralOptInRequest(BaseModel):
    consent_id: UUID
    owner_confirmed: bool


class LendingOfferResponse(BaseModel):
    id: UUID
    lender_name: str
    product_name: str
    sanction_amount_inr: FiniteFloat
    tenure_days: int
    annual_interest_rate_pct: FiniteFloat
    apr_pct: FiniteFloat
    processing_fee_inr: FiniteFloat
    cooling_off_days: int
    kfs_payload: dict[str, Any]
    kfs_url: Optional[str]
    display_rank: int


class ReferralOffersResponse(BaseModel):
    referral_request_id: UUID
    status: str
    lsp_notice: str
    offers: list[LendingOfferResponse]
