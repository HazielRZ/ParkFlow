#!/usr/bin/env bash
set -euo pipefail

if [ -z "${REPL_PF_PASSWORD:-}" ]; then
    echo "[00_init_replication] ERROR: REPL_PF_PASSWORD no está definido." >&2
    exit 1
fi

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname postgres <<'EOSQL'
CREATE EXTENSION IF NOT EXISTS pgaudit;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
EOSQL

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname template1 <<'EOSQL'
CREATE EXTENSION IF NOT EXISTS pgaudit;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
EOSQL

psql -v ON_ERROR_STOP=1 \
    --username "${POSTGRES_USER:-postgres}" \
    --dbname postgres \
    -v repl_pass="${REPL_PF_PASSWORD}" <<'EOSQL'
SELECT format(
    'CREATE ROLE repl_pf WITH LOGIN REPLICATION PASSWORD %L',
    :'repl_pass'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'repl_pf')
\gexec

SELECT format(
    'ALTER ROLE repl_pf WITH LOGIN REPLICATION PASSWORD %L',
    :'repl_pass'
)
\gexec

SELECT pg_create_physical_replication_slot('slot_mirror')
WHERE NOT EXISTS (SELECT 1 FROM pg_replication_slots WHERE slot_name = 'slot_mirror');

SELECT pg_create_physical_replication_slot('slot_replica')
WHERE NOT EXISTS (SELECT 1 FROM pg_replication_slots WHERE slot_name = 'slot_replica');

ALTER SYSTEM SET synchronous_standby_names = 'FIRST 1 (pg_mirror)';
EOSQL
