-- FounderOS v1 MVP Canonical PostgreSQL 15 Schema (Hardened Phase 3)
-- Includes:
--   1. PostgreSQL Row-Level Security (RLS) on ALL tenant tables
--   2. Decoupled DPDP hard-erasure vs. PII-free Statutory Compliance Ledger
--   3. DB Unique Constraints & ingestion_batches for strict ingestion idempotency
--   4. Standardized AA Financial Event schema support

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- 1. Users (MSME Owners)
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(255) NOT NULL,
    phone VARCHAR(32),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Businesses (Tenant root)
CREATE TABLE businesses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(255) NOT NULL,
    archetype VARCHAR(32) NOT NULL CHECK (archetype IN ('retail', 'restaurant', 'wholesale', 'service', 'manufacturing')),
    revenue_mode VARCHAR(32) NOT NULL CHECK (revenue_mode IN ('daily_cash', 'invoice_driven', 'hybrid')),
    opening_balance_inr NUMERIC(14, 2) NOT NULL DEFAULT 0.00,
    balance_as_of DATE NOT NULL DEFAULT CURRENT_DATE,
    inflow_haircut NUMERIC(4, 3) NOT NULL DEFAULT 0.100 CHECK (inflow_haircut >= 0.000 AND inflow_haircut <= 0.300),
    overdraft_limit_inr NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (overdraft_limit_inr >= 0.00),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_businesses_owner ON businesses(owner_id);

-- 3. DPDP Consent Ledger (Purpose-bound, revocable, deletable)
CREATE TABLE consent_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    source_type VARCHAR(32) NOT NULL CHECK (source_type IN ('csv_upload', 'aa_sandbox', 'partner_fiu_aa', 'sample')),
    purpose VARCHAR(64) NOT NULL CHECK (purpose IN ('cashflow_forecasting', 'health_scoring', 'lending_referral')),
    scope_fi_types JSONB NOT NULL DEFAULT '[]'::jsonb,
    status VARCHAR(24) NOT NULL CHECK (status IN ('pending', 'active', 'revoked', 'expired', 'deleted')),
    partner_fiu_id VARCHAR(128),
    aa_consent_handle VARCHAR(128),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    deleted_at TIMESTAMPTZ
);
CREATE INDEX idx_consent_business_status ON consent_records(business_id, status);

-- 4. Ingestion Batches (Idempotency Key + File SHA-256 Enforcement)
CREATE TABLE ingestion_batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    idempotency_key VARCHAR(128) NOT NULL,
    source_type VARCHAR(32) NOT NULL CHECK (source_type IN ('csv_tx', 'csv_invoice', 'aa_sandbox', 'partner_fiu_aa', 'sample')),
    payload_sha256 VARCHAR(64) NOT NULL,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(24) NOT NULL DEFAULT 'completed' CHECK (status IN ('pending', 'completed', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_ingestion_batch_idempotency UNIQUE (business_id, idempotency_key),
    CONSTRAINT uq_ingestion_batch_sha256 UNIQUE (business_id, source_type, payload_sha256)
);

-- 5. Cash Transactions (Unified bank/UPI/cash ledger + AA external_ref uniqueness)
CREATE TABLE cash_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    batch_id UUID REFERENCES ingestion_batches(id) ON DELETE SET NULL,
    tx_date DATE NOT NULL,
    direction VARCHAR(16) NOT NULL CHECK (direction IN ('inflow', 'outflow')),
    amount_inr NUMERIC(14, 2) NOT NULL CHECK (amount_inr > 0),
    currency VARCHAR(3) NOT NULL DEFAULT 'INR' CHECK (currency = 'INR'),
    category VARCHAR(48) NOT NULL DEFAULT 'other',
    mode VARCHAR(24) NOT NULL DEFAULT 'OTHER',
    fi_type VARCHAR(24) NOT NULL DEFAULT 'DEPOSIT',
    counterparty VARCHAR(255),
    source VARCHAR(32) NOT NULL CHECK (source IN ('csv', 'aa_sandbox', 'partner_fiu', 'sample')),
    external_ref VARCHAR(128),
    dedup_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_cash_tx_dedup UNIQUE (business_id, dedup_hash)
);
CREATE INDEX idx_cash_tx_biz_date ON cash_transactions(business_id, tx_date);
CREATE UNIQUE INDEX uq_cash_tx_external_ref
    ON cash_transactions(business_id, source, external_ref)
    WHERE external_ref IS NOT NULL;

-- 6. Invoices (Receivables & Payables Ledger for Invoice-Driven MSMEs)
CREATE TABLE invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    batch_id UUID REFERENCES ingestion_batches(id) ON DELETE SET NULL,
    invoice_number VARCHAR(128) NOT NULL,
    direction VARCHAR(16) NOT NULL CHECK (direction IN ('receivable', 'payable')),
    counterparty_name VARCHAR(255) NOT NULL,
    issue_date DATE NOT NULL,
    due_date DATE NOT NULL,
    amount_inr NUMERIC(14, 2) NOT NULL CHECK (amount_inr > 0),
    paid_amount_inr NUMERIC(14, 2) NOT NULL DEFAULT 0.00 CHECK (paid_amount_inr >= 0),
    paid_date DATE,
    status VARCHAR(24) NOT NULL CHECK (status IN ('open', 'partial', 'paid', 'overdue', 'disputed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_invoice_biz_dir_num UNIQUE (business_id, direction, invoice_number)
);
CREATE INDEX idx_invoices_biz_status_due ON invoices(business_id, direction, status, due_date);

-- 7. Forecast Runs (56-day horizon + confidence cones + snaive benchmark)
CREATE TABLE forecast_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    horizon_days INTEGER NOT NULL DEFAULT 56,
    model_tier VARCHAR(48) NOT NULL,
    haircut_applied NUMERIC(4, 3) NOT NULL,
    opening_balance_inr NUMERIC(14, 2) NOT NULL,
    data_coverage_days INTEGER NOT NULL,
    confidence_tier VARCHAR(16) NOT NULL CHECK (confidence_tier IN ('low', 'medium', 'high')),
    first_shortfall_day INTEGER,
    first_shortfall_date DATE,
    lowest_balance_inr NUMERIC(14, 2) NOT NULL,
    lowest_balance_date DATE NOT NULL,
    snaive_risk_flag BOOLEAN,
    daily_series JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_forecast_runs_biz_created ON forecast_runs(business_id, created_at DESC);

-- 8. Business Health Score Snapshots
CREATE TABLE health_score_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    forecast_run_id UUID NOT NULL REFERENCES forecast_runs(id) ON DELETE CASCADE,
    as_of_date DATE NOT NULL,
    score NUMERIC(5, 2) NOT NULL CHECK (score >= 0 AND score <= 100),
    band VARCHAR(16) NOT NULL CHECK (band IN ('0-40', '40-60', '60-80', '80-100')),
    band_label VARCHAR(24) NOT NULL CHECK (band_label IN ('critical', 'watch', 'stable', 'strong')),
    lowest_component VARCHAR(32) NOT NULL,
    components JSONB NOT NULL,
    raw_metrics JSONB NOT NULL,
    data_coverage_days INTEGER NOT NULL,
    is_partial BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_health_biz_created ON health_score_snapshots(business_id, created_at DESC);

-- 9. Ranked Action Recommendations ("WHAT + WHY")
CREATE TABLE action_recommendations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    forecast_run_id UUID NOT NULL REFERENCES forecast_runs(id) ON DELETE CASCADE,
    rank INTEGER NOT NULL,
    urgency VARCHAR(16) NOT NULL CHECK (urgency IN ('critical', 'high', 'medium', 'low')),
    category VARCHAR(48) NOT NULL,
    impact_inr NUMERIC(14, 2) NOT NULL,
    target_date DATE,
    action_title VARCHAR(255) NOT NULL,
    why_summary TEXT NOT NULL,
    structured_payload JSONB NOT NULL,
    grounded_explanation TEXT NOT NULL,
    explanation_source VARCHAR(32) NOT NULL CHECK (explanation_source IN ('llm_verified', 'deterministic_template')),
    status VARCHAR(24) NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'completed', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_actions_biz_run ON action_recommendations(business_id, forecast_run_id, rank);

-- 10. RBI Digital Lending 2025 Referral Requests & Neutral KFS Offers
CREATE TABLE referral_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    consent_id UUID NOT NULL REFERENCES consent_records(id) ON DELETE RESTRICT,
    eligibility_passed BOOLEAN NOT NULL,
    eligibility_reasons JSONB NOT NULL,
    score_at_request NUMERIC(5, 2) NOT NULL,
    shortfall_predicted BOOLEAN NOT NULL,
    owner_opted_in BOOLEAN NOT NULL DEFAULT FALSE,
    opted_in_at TIMESTAMPTZ,
    status VARCHAR(24) NOT NULL CHECK (status IN ('checked', 'submitted', 'offers_received', 'declined')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE lending_offers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    referral_request_id UUID NOT NULL REFERENCES referral_requests(id) ON DELETE CASCADE,
    lender_name VARCHAR(128) NOT NULL,
    product_name VARCHAR(128) NOT NULL,
    sanction_amount_inr NUMERIC(14, 2) NOT NULL,
    tenure_days INTEGER NOT NULL,
    annual_interest_rate_pct NUMERIC(5, 2) NOT NULL,
    apr_pct NUMERIC(5, 2) NOT NULL,
    processing_fee_inr NUMERIC(12, 2) NOT NULL,
    cooling_off_days INTEGER NOT NULL,
    kfs_payload JSONB NOT NULL,
    kfs_url VARCHAR(512),
    display_rank INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_lending_offers_biz ON lending_offers(business_id);

-- 11. Grounded Chat History
CREATE TABLE chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    business_id UUID NOT NULL REFERENCES businesses(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    cited_metrics JSONB NOT NULL DEFAULT '[]'::jsonb,
    guardrail_status VARCHAR(24) NOT NULL DEFAULT 'passed' CHECK (guardrail_status IN ('passed', 'fallback', 'refused')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_chat_biz_created ON chat_messages(business_id, created_at);

-- 12. Decoupled Statutory Compliance & DPDP Erasure Ledger (NO FK CASCADE to businesses/users!)
-- Retains non-PII regulatory proof (KFS snapshots, referral consent hashes, DPDP erasure receipts)
-- across operational hard-erasure.
CREATE TABLE statutory_audit_ledger (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_ref_hash VARCHAR(64) NOT NULL,
    actor_ref_hash VARCHAR(64) NOT NULL,
    regulation_scope VARCHAR(32) NOT NULL CHECK (regulation_scope IN ('dpdp_2025', 'rbi_dl_2025', 'aa_fiu', 'security')),
    event_type VARCHAR(64) NOT NULL,
    retention_until DATE NOT NULL DEFAULT (CURRENT_DATE + INTERVAL '8 years')::date,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_statutory_tenant_hash ON statutory_audit_ledger(tenant_ref_hash, created_at DESC);

-- ============================================================================
-- PostgreSQL Row-Level Security (RLS) Enforcement on ALL Tenant Tables
-- Session GUCs set per request:
--   app.current_user_id     (UUID string)
--   app.current_business_id (UUID string, optional for business-list queries)
--   app.bypass_rls          ('true' strictly for internal worker/system tasks)
-- ============================================================================
ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;
ALTER TABLE businesses FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_businesses_policy ON businesses
    USING (
        current_setting('app.bypass_rls', true) = 'true'
        OR owner_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
    )
    WITH CHECK (
        current_setting('app.bypass_rls', true) = 'true'
        OR owner_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid
    );

DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'consent_records',
        'ingestion_batches',
        'cash_transactions',
        'invoices',
        'forecast_runs',
        'health_score_snapshots',
        'action_recommendations',
        'referral_requests',
        'lending_offers',
        'chat_messages'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY;', tbl);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY;', tbl);
        EXECUTE format(
            'CREATE POLICY tenant_%I_policy ON %I '
            'USING ('
            '  current_setting(''app.bypass_rls'', true) = ''true'' '
            '  OR business_id IN ('
            '    SELECT id FROM businesses '
            '    WHERE owner_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::uuid'
            '  )'
            ') '
            'WITH CHECK ('
            '  current_setting(''app.bypass_rls'', true) = ''true'' '
            '  OR business_id IN ('
            '    SELECT id FROM businesses '
            '    WHERE owner_id = NULLIF(current_setting(''app.current_user_id'', true), '''')::uuid'
            '  )'
            ');',
            tbl, tbl
        );
    END LOOP;
END $$;
