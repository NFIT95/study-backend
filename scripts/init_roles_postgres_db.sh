#!/bin/sh
set -eu

psql -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    -v db_name="$POSTGRES_DB" \
    -v migrator_pass="$POSTGRES_MIGRATOR_PASSWORD" \
    -v app_pass="$POSTGRES_APP_PASSWORD" \
    -v readonly_pass="$POSTGRES_READONLY_PASSWORD" <<'EOSQL'

    -- lock down default PUBLIC privileges
    REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
    REVOKE ALL ON SCHEMA public FROM PUBLIC;

    -- create the schema/migration owner role and schema
    CREATE ROLE oltp_migrator LOGIN PASSWORD :'migrator_pass' CONNECTION LIMIT 5;
    GRANT CONNECT, CREATE ON DATABASE :"db_name" TO oltp_migrator;
    CREATE SCHEMA IF NOT EXISTS oltp AUTHORIZATION oltp_migrator;

    -- create NOLOGIN permission group roles
    CREATE ROLE oltp_readonly NOLOGIN;
    CREATE ROLE oltp_readwrite NOLOGIN;

    GRANT CONNECT ON DATABASE :"db_name" TO oltp_readonly;
    GRANT USAGE ON SCHEMA oltp TO oltp_readonly;
    GRANT SELECT ON ALL TABLES IN SCHEMA oltp TO oltp_readonly;

    GRANT oltp_readonly TO oltp_readwrite;
    GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA oltp TO oltp_readwrite;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA oltp TO oltp_readwrite;

    -- automatically grant permissions on future tables created by oltp_migrator
    ALTER DEFAULT PRIVILEGES FOR ROLE oltp_migrator IN SCHEMA oltp
        GRANT SELECT ON TABLES TO oltp_readonly;

    ALTER DEFAULT PRIVILEGES FOR ROLE oltp_migrator IN SCHEMA oltp
        GRANT INSERT, UPDATE, DELETE ON TABLES TO oltp_readwrite;

    ALTER DEFAULT PRIVILEGES FOR ROLE oltp_migrator IN SCHEMA oltp
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA oltp TO oltp_readwrite;

    -- create API server LOGIN accounts
    CREATE ROLE fastapi_app LOGIN PASSWORD :'app_pass' CONNECTION LIMIT 20;
    GRANT oltp_readwrite TO fastapi_app;

    CREATE ROLE fastapi_readonly LOGIN PASSWORD :'readonly_pass' CONNECTION LIMIT 20;
    GRANT oltp_readonly TO fastapi_readonly;
EOSQL