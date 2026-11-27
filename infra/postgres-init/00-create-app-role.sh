#!/usr/bin/env bash
# infra/postgres-init/00-create-app-role.sh
# Runs automatically on first `docker compose up`.
set -euo pipefail

APP_PASS="${VAULTRAG_APP_PASSWORD:-vaultrag_dev_pass}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
-- 1. Create the non-superuser application role
DO \$\$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'vaultrag_app') THEN
        CREATE ROLE vaultrag_app WITH LOGIN PASSWORD '${APP_PASS}'
            NOSUPERUSER NOCREATEDB NOCREATEROLE;
    END IF;
END
\$\$;

-- 2. Grant connect and usage on the target database
GRANT CONNECT ON DATABASE "${POSTGRES_DB}" TO vaultrag_app;
GRANT USAGE ON SCHEMA public TO vaultrag_app;

-- 3. Default privileges so Alembic-created tables are accessible
ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO vaultrag_app;
ALTER DEFAULT PRIVILEGES FOR ROLE "${POSTGRES_USER}" IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO vaultrag_app;
EOSQL
