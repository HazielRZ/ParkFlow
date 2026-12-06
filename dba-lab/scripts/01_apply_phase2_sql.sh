#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Ejecutor secuencial de Fase 2 (scripts SQL 01..06)
# Lee las contraseñas desde /dba-lab/.env y las inyecta por variables de psql (-v)
# sin hardcodear secretos en los archivos SQL.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${LAB_DIR}/.env"
SQL_DIR="${LAB_DIR}/sql"
PRIMARY_CONTAINER="${PRIMARY_CONTAINER:-pf-pg-primary}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "[ERROR] No existe ${ENV_FILE}. Copia .env.example a .env y configura tus contraseñas." >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

PG_SUPER="${POSTGRES_SUPERUSER:-postgres}"

REQUIRED_VARS=(
    DBA_PF_PASSWORD
    APP_PF_PASSWORD
    VIEWER_PF_PASSWORD
    AUDIT_PF_PASSWORD
    REPL_PF_PASSWORD
    BACKUP_PF_PASSWORD
)

for var_name in "${REQUIRED_VARS[@]}"; do
    val="${!var_name:-}"
    if [ -z "${val}" ] || [[ "${val}" == CHANGE_ME_* ]]; then
        echo "[ERROR] La variable ${var_name} en .env está vacía o conserva el marcador CHANGE_ME_*." >&2
        exit 1
    fi
done

run_sql() {
    local sql_file="$1"
    shift
    echo ""
    echo "========================================================================"
    echo "[$(date -Iseconds)] Ejecutando $(basename "${sql_file}") en ${PRIMARY_CONTAINER}"
    echo "========================================================================"
    docker exec -i "${PRIMARY_CONTAINER}" \
        psql -v ON_ERROR_STOP=1 -U "${PG_SUPER}" -d postgres "$@" < "${sql_file}"
}

run_sql "${SQL_DIR}/01_tablespaces.sql"

run_sql "${SQL_DIR}/02_roles_privilegios.sql" \
    -v dba_pf_password="${DBA_PF_PASSWORD}" \
    -v app_pf_password="${APP_PF_PASSWORD}" \
    -v viewer_pf_password="${VIEWER_PF_PASSWORD}" \
    -v audit_pf_password="${AUDIT_PF_PASSWORD}" \
    -v repl_pf_password="${REPL_PF_PASSWORD}" \
    -v backup_pf_password="${BACKUP_PF_PASSWORD}"

run_sql "${SQL_DIR}/03_schema_parkflow.sql"
run_sql "${SQL_DIR}/04_audit_triggers.sql"
run_sql "${SQL_DIR}/05_seed_100k.sql"
run_sql "${SQL_DIR}/06_indices_mantenimiento.sql"

echo ""
echo "[OK] Fase 2 aplicada íntegramente en ${PRIMARY_CONTAINER}."
