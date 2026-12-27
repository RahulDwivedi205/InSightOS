-- Run once as Postgres admin after Alembic migrations to create a least-privilege
-- application role that cannot bypass Row-Level Security (RLS).

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'insightos_app') THEN
    CREATE ROLE insightos_app LOGIN PASSWORD 'change_me_in_production' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
  END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO insightos_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO insightos_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO insightos_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO insightos_app;
