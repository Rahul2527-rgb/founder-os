-- Provision non-superuser application role for AWS RDS PostgreSQL 15
-- Ensures FORCE ROW LEVEL SECURITY applies to every application query.
-- Usage: psql -v app_password="'<STRONG_PASSWORD>'" -f infra/aws/bootstrap_rls_role.sql

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'founderos_app') THEN
        CREATE ROLE founderos_app LOGIN PASSWORD 'REPLACE_WITH_SECRET_AT_DEPLOY' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END $$;

GRANT USAGE ON SCHEMA public TO founderos_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO founderos_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO founderos_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO founderos_app;
