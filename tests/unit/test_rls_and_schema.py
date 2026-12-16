"""Static & structural verification of docs/schema.sql RLS, constraints, and decoupled audit."""

from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "docs" / "schema.sql"

TENANT_TABLES = [
    "businesses",
    "consent_records",
    "ingestion_batches",
    "cash_transactions",
    "invoices",
    "forecast_runs",
    "health_score_snapshots",
    "action_recommendations",
    "referral_requests",
    "lending_offers",
    "chat_messages",
]


def test_rls_enforced_on_all_tenant_tables():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    assert "ALTER TABLE businesses ENABLE ROW LEVEL SECURITY;" in sql
    assert "ALTER TABLE businesses FORCE ROW LEVEL SECURITY;" in sql
    for tbl in TENANT_TABLES:
        assert tbl in sql, f"Missing tenant table {tbl} in schema.sql"
        if tbl != "businesses":
            assert f"'{tbl}'" in sql, f"Missing RLS loop entry for {tbl}"


def test_statutory_audit_is_decoupled_from_dpdp_cascade():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    block = sql.split("CREATE TABLE statutory_audit_ledger")[1].split(";")[0]
    assert "REFERENCES businesses" not in block
    assert "REFERENCES users" not in block
    assert "ON DELETE CASCADE" not in block


def test_ingestion_idempotency_constraints_exist():
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    assert "uq_ingestion_batch_idempotency" in sql
    assert "uq_ingestion_batch_sha256" in sql
    assert "uq_cash_tx_dedup" in sql
    assert "uq_cash_tx_external_ref" in sql
    assert "uq_invoice_biz_dir_num" in sql
