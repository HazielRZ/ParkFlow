#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Pruebas Automatizadas Unidad 4 (Logs WAL, Recuperación ante Fallo e Índices)
# Genera evidencia con marcas de tiempo en /dba-lab/evidencias/u4_<fecha>.log

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${LAB_DIR}/.env"
EVIDENCIAS_DIR="${LAB_DIR}/evidencias"
SQL_U4="${LAB_DIR}/sql/06_indices_mantenimiento.sql"
TIMESTAMP_FILE="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${EVIDENCIAS_DIR}/u4_${TIMESTAMP_FILE}.log"

PRIMARY_CONTAINER="${PRIMARY_CONTAINER:-pf-pg-primary}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "[ERROR] No se encontró ${ENV_FILE}." >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

PG_SUPER="${POSTGRES_SUPERUSER:-postgres}"
if [ -z "${POSTGRES_SUPERUSER_PASSWORD:-}" ] || [[ "${POSTGRES_SUPERUSER_PASSWORD}" == CHANGE_ME_* ]]; then
    echo "[ERROR] POSTGRES_SUPERUSER_PASSWORD no configurado en .env" >&2
    exit 1
fi

mkdir -p "${EVIDENCIAS_DIR}"
exec > >(tee -a "${LOG_FILE}") 2>&1

PASS_COUNT=0
FAIL_COUNT=0

print_header() {
    local code="$1"
    local role="$2"
    local expected="$3"
    echo ""
    echo "========================================================================"
    echo " PRUEBA   : ${code}"
    echo " FECHA    : $(date -Iseconds)"
    echo " ROL/USER : ${role}"
    echo " ESPERADO : ${expected}"
    echo "========================================================================"
}

record_result() {
    local status="$1"
    local code="$2"
    local observed="$3"
    echo " OBSERVADO: ${observed}"
    if [ "${status}" = "PASS" ]; then
        PASS_COUNT=$((PASS_COUNT + 1))
        echo " ESTADO   : [PASS] ${code}"
    else
        FAIL_COUNT=$((FAIL_COUNT + 1))
        echo " ESTADO   : [FAIL] ${code}"
    fi
}

echo "########################################################################"
echo "# ParkFlow ABD — Bitácora de Evidencias UNIDAD 4 (WAL / Crash / Índices)"
echo "# Inicio: $(date -Iseconds) | Log: ${LOG_FILE}"
echo "########################################################################"

# U4-01: Inspección de WAL, archivado, pgaudit y bitácora del servidor
print_header "U4-01" "${PG_SUPER} (superuser)" "wal_level=replica, archive_mode=on, wal_log_hints=on, pgaudit activo y logs visibles en stderr"
cfg_out=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc \
    "SELECT name || '=' || setting FROM pg_settings WHERE name IN ('wal_level','archive_mode','wal_log_hints','shared_preload_libraries','pgaudit.log') ORDER BY name;")
echo "${cfg_out}"
echo "--- Últimas 10 líneas de log de ${PRIMARY_CONTAINER} ---"
docker logs --tail 10 "${PRIMARY_CONTAINER}" 2>&1

if echo "${cfg_out}" | grep -q "wal_level=replica" && echo "${cfg_out}" | grep -q "archive_mode=on" && echo "${cfg_out}" | grep -q "pgaudit"; then
    record_result "PASS" "U4-01" "Parámetros WAL, pgaudit y archivado verificados."
else
    record_result "FAIL" "U4-01" "Configuración WAL o pgaudit incompleta."
fi

# U4-02: Crash recovery (SIGKILL) y validación de integridad tras reinicio
print_header "U4-02" "${PG_SUPER} / docker" "Tras SIGKILL, PostgreSQL ejecuta crash recovery automático con WAL y conserva las filas de historial_ocupacion"
count_before=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc "SELECT COUNT(*) FROM public.historial_ocupacion;")
echo "Filas en historial_ocupacion antes de SIGKILL: ${count_before}"

crash_start_epoch=$(date +%s)
echo "[$(date -Iseconds)] Enviando SIGKILL a ${PRIMARY_CONTAINER}..."
docker kill -s SIGKILL "${PRIMARY_CONTAINER}" >/dev/null
sleep 2

echo "[$(date -Iseconds)] Reiniciando ${PRIMARY_CONTAINER}..."
docker start "${PRIMARY_CONTAINER}" >/dev/null

ready=false
for _ in $(seq 1 30); do
    if docker exec "${PRIMARY_CONTAINER}" pg_isready -U "${PG_SUPER}" -d parkflow_prod >/dev/null 2>&1; then
        ready=true
        break
    fi
    sleep 1
done
crash_end_epoch=$(date +%s)
recovery_secs=$((crash_end_epoch - crash_start_epoch))

echo "--- Trazas de crash recovery en docker logs ---"
recovery_logs=$(docker logs --since "${crash_start_epoch}" "${PRIMARY_CONTAINER}" 2>&1)
echo "${recovery_logs}" | grep -iE "not properly shut down|redo|recovery|ready to accept" || true

count_after=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc "SELECT COUNT(*) FROM public.historial_ocupacion;")
echo "Filas en historial_ocupacion después de recovery: ${count_after} (tiempo=${recovery_secs}s)"

# Esperar breve estabilización de réplicas tras el reinicio del primario
sleep 4
repl_state=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc \
    "SELECT application_name || ':' || state || ':' || sync_state FROM pg_stat_replication ORDER BY application_name;")
echo "Estado de réplicas post-recovery:"
echo "${repl_state}"

if [ "${ready}" = true ] && [ "${count_before}" = "${count_after}" ]; then
    record_result "PASS" "U4-02" "Crash recovery completado en ${recovery_secs}s sin pérdida de datos (${count_after} filas)."
else
    record_result "FAIL" "U4-02" "Fallo en recuperación o discrepancia de filas (${count_before} vs ${count_after})."
fi

# U4-03: Benchmark EXPLAIN (ANALYZE, BUFFERS), creación de índice en ts_idx, VACUUM ANALYZE y REINDEX CONCURRENTLY
print_header "U4-03" "${PG_SUPER} / dba_pf" "Mejora de plan de ejecución en historial_ocupacion tras crear índice en ts_idx, VACUUM ANALYZE y REINDEX INDEX CONCURRENTLY"
idx_out=$(docker exec -i "${PRIMARY_CONTAINER}" psql -v ON_ERROR_STOP=1 -U "${PG_SUPER}" -d postgres < "${SQL_U4}")
echo "${idx_out}"

if echo "${idx_out}" | grep -q "idx_historial_zona_franja_fecha_cov" && echo "${idx_out}" | grep -q "ts_idx" && echo "${idx_out}" | grep -q "REINDEX"; then
    record_result "PASS" "U4-03" "Plan de ejecución capturado, índice creado en ts_idx, VACUUM ANALYZE y REINDEX CONCURRENTLY exitosos."
else
    record_result "FAIL" "U4-03" "No se completó el flujo de optimización de 06_indices_mantenimiento.sql."
fi

echo ""
echo "========================================================================"
echo " RESUMEN UNIDAD 4 | PASS: ${PASS_COUNT} | FAIL: ${FAIL_COUNT}"
echo " Evidencia guardada en: ${LOG_FILE}"
echo "========================================================================"

[ "${FAIL_COUNT}" -eq 0 ]
