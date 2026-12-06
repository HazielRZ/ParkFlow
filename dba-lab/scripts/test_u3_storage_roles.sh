#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Pruebas Automatizadas Unidad 3 (Almacenamiento, Cuotas y Roles)
# Genera evidencia con marcas de tiempo en /dba-lab/evidencias/u3_<fecha>.log

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${LAB_DIR}/.env"
EVIDENCIAS_DIR="${LAB_DIR}/evidencias"
TIMESTAMP_FILE="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${EVIDENCIAS_DIR}/u3_${TIMESTAMP_FILE}.log"

PRIMARY_CONTAINER="${PRIMARY_CONTAINER:-pf-pg-primary}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "[ERROR] No se encontró ${ENV_FILE}. Copia .env.example a .env primero." >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

PG_SUPER="${POSTGRES_SUPERUSER:-postgres}"
for v in POSTGRES_SUPERUSER_PASSWORD DBA_PF_PASSWORD APP_PF_PASSWORD VIEWER_PF_PASSWORD AUDIT_PF_PASSWORD REPL_PF_PASSWORD; do
    if [ -z "${!v:-}" ] || [[ "${!v}" == CHANGE_ME_* ]]; then
        echo "[ERROR] Variable ${v} no configurada en .env" >&2
        exit 1
    fi
done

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

run_psql_role() {
    local role="$1"
    local pass="$2"
    local db="$3"
    local sql="$4"
    docker exec -i -e PGPASSWORD="${pass}" "${PRIMARY_CONTAINER}" \
        psql -h 127.0.0.1 -U "${role}" -d "${db}" -v ON_ERROR_STOP=1 -Atqc "${sql}"
}

echo "########################################################################"
echo "# ParkFlow ABD — Bitácora de Evidencias UNIDAD 3 (Almacenamiento/Roles)"
echo "# Inicio: $(date -Iseconds) | Log: ${LOG_FILE}"
echo "########################################################################"

# U3-01: Verificar 6 tablespaces acotados y asignación de bases
print_header "U3-01" "${PG_SUPER} (superuser)" "6 puntos de montaje /tablespaces/ts_* acotados y bases parkflow_prod (ts_prod) / parkflow_analytics (ts_analytics)"
docker exec "${PRIMARY_CONTAINER}" df -h /tablespaces/ts_*
db_ts_out=$(run_psql_role "${PG_SUPER}" "${POSTGRES_SUPERUSER_PASSWORD}" "postgres" \
    "SELECT d.datname || ':' || t.spcname FROM pg_database d JOIN pg_tablespace t ON t.oid = d.dattablespace WHERE d.datname IN ('parkflow_prod','parkflow_analytics') ORDER BY d.datname;")
echo "${db_ts_out}"
if echo "${db_ts_out}" | grep -q "parkflow_prod:ts_prod" && echo "${db_ts_out}" | grep -q "parkflow_analytics:ts_analytics"; then
    record_result "PASS" "U3-01" "Tablespaces acotados montados y bases asociadas correctamente."
else
    record_result "FAIL" "U3-01" "Asignación de tablespaces de bases no coincide."
fi

# U3-02: Prueba de agotamiento de cuota en ts_cuota_a (30M) con app_pf
print_header "U3-02" "app_pf" "Llenado de ts_cuota_a (30M) provoca error de espacio agotado (SQLSTATE 53100 / No space left on device)"
set +e
quota_out=$(docker exec -i -e PGPASSWORD="${APP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
    psql -h 127.0.0.1 -U app_pf -d parkflow_prod -v ON_ERROR_STOP=1 <<'EOSQL' 2>&1
DROP TABLE IF EXISTS public.prueba_cuota_a;
CREATE TABLE public.prueba_cuota_a (id SERIAL PRIMARY KEY, relleno TEXT) TABLESPACE ts_cuota_a;
INSERT INTO public.prueba_cuota_a (relleno)
SELECT repeat('A', 2000) FROM generate_series(1, 30000);
EOSQL
)
quota_rc=$?
set -e
echo "${quota_out}"
# Limpiar objeto de prueba como app_pf
run_psql_role "app_pf" "${APP_PF_PASSWORD}" "parkflow_prod" "DROP TABLE IF EXISTS public.prueba_cuota_a;" >/dev/null 2>&1 || true

if [ "${quota_rc}" -ne 0 ] && echo "${quota_out}" | grep -qiE "No space left on device|could not extend file|53100"; then
    record_result "PASS" "U3-02" "Cuota de 30M en ts_cuota_a respetada: PostgreSQL detuvo la inserción por espacio agotado y se limpió la tabla."
else
    record_result "FAIL" "U3-02" "No se produjo el error esperado de límite físico en ts_cuota_a (rc=${quota_rc})."
fi

# U3-03: Cuota diferenciada ts_cuota_b (60M) — app_pf denegado, dba_pf permitido
print_header "U3-03" "app_pf vs dba_pf" "app_pf rechazado en ts_cuota_b (sin permiso); dba_pf crea y elimina objeto en ts_cuota_b (60M)"
set +e
app_b_out=$(run_psql_role "app_pf" "${APP_PF_PASSWORD}" "parkflow_prod" \
    "CREATE TABLE public.prueba_cuota_b_denegada (id int) TABLESPACE ts_cuota_b;" 2>&1)
app_b_rc=$?
set -e
echo "Intento app_pf en ts_cuota_b: ${app_b_out}"

dba_b_out=$(run_psql_role "dba_pf" "${DBA_PF_PASSWORD}" "parkflow_prod" \
    "DROP TABLE IF EXISTS public.prueba_cuota_b_ok; CREATE TABLE public.prueba_cuota_b_ok (id int, txt text) TABLESPACE ts_cuota_b; INSERT INTO public.prueba_cuota_b_ok VALUES (1, 'cuota_60m_ok'); SELECT txt FROM public.prueba_cuota_b_ok; DROP TABLE public.prueba_cuota_b_ok;" 2>&1)
echo "Intento dba_pf en ts_cuota_b: ${dba_b_out}"

if [ "${app_b_rc}" -ne 0 ] && echo "${app_b_out}" | grep -qi "permission denied" && echo "${dba_b_out}" | grep -q "cuota_60m_ok"; then
    record_result "PASS" "U3-03" "Aislamiento de cuota ts_cuota_b validado para app_pf (denegado) y dba_pf (permitido)."
else
    record_result "FAIL" "U3-03" "Fallo en validación de permisos/cuota diferenciada en ts_cuota_b."
fi

# U3-04: Matriz de mínimo privilegio y restricciones de negocio
print_header "U3-04" "viewer_pf / app_pf / repl_pf" "Bloqueo de escritura y columna password_hash para viewer_pf; bloqueo de correo externo y DELETE en historial/audit para app_pf; bloqueo SQL para repl_pf"
u3_04_ok=true

viewer_read=$(run_psql_role "viewer_pf" "${VIEWER_PF_PASSWORD}" "parkflow_prod" "SELECT COUNT(*) FROM public.zonas;")
echo "viewer_pf SELECT zonas = ${viewer_read}"
[ "${viewer_read}" = "4" ] || u3_04_ok=false

set +e
viewer_hash=$(run_psql_role "viewer_pf" "${VIEWER_PF_PASSWORD}" "parkflow_prod" "SELECT password_hash FROM public.usuarios LIMIT 1;" 2>&1)
viewer_hash_rc=$?
viewer_write=$(run_psql_role "viewer_pf" "${VIEWER_PF_PASSWORD}" "parkflow_prod" "UPDATE public.zonas SET activa = false WHERE id = 1;" 2>&1)
viewer_write_rc=$?
app_bad_mail=$(run_psql_role "app_pf" "${APP_PF_PASSWORD}" "parkflow_prod" "INSERT INTO public.usuarios (correo, nombre_completo, password_hash, rol) VALUES ('intruso@gmail.com','Test','h','Estudiante');" 2>&1)
app_bad_mail_rc=$?
app_del_hist=$(run_psql_role "app_pf" "${APP_PF_PASSWORD}" "parkflow_prod" "DELETE FROM public.historial_ocupacion WHERE id = 1;" 2>&1)
app_del_hist_rc=$?
app_del_audit=$(run_psql_role "app_pf" "${APP_PF_PASSWORD}" "parkflow_prod" "DELETE FROM audit.bitacora_cambios;" 2>&1)
app_del_audit_rc=$?
repl_conn=$(run_psql_role "repl_pf" "${REPL_PF_PASSWORD}" "parkflow_prod" "SELECT 1;" 2>&1)
repl_conn_rc=$?
set -e

echo "viewer_pf password_hash (rc=${viewer_hash_rc}): ${viewer_hash}"
echo "viewer_pf UPDATE zonas  (rc=${viewer_write_rc}): ${viewer_write}"
echo "app_pf correo gmail     (rc=${app_bad_mail_rc}): ${app_bad_mail}"
echo "app_pf DELETE historial (rc=${app_del_hist_rc}): ${app_del_hist}"
echo "app_pf DELETE audit     (rc=${app_del_audit_rc}): ${app_del_audit}"
echo "repl_pf CONNECT SQL     (rc=${repl_conn_rc}): ${repl_conn}"

if [ "${viewer_hash_rc}" -eq 0 ] || [ "${viewer_write_rc}" -eq 0 ] || [ "${app_bad_mail_rc}" -eq 0 ] || [ "${app_del_hist_rc}" -eq 0 ] || [ "${app_del_audit_rc}" -eq 0 ] || [ "${repl_conn_rc}" -eq 0 ]; then
    u3_04_ok=false
fi

if [ "${u3_04_ok}" = true ]; then
    record_result "PASS" "U3-04" "Todas las restricciones de mínimo privilegio y dominio institucional fueron aplicadas."
else
    record_result "FAIL" "U3-04" "Al menos una operación prohibida no fue bloqueada."
fi

echo ""
echo "========================================================================"
echo " RESUMEN UNIDAD 3 | PASS: ${PASS_COUNT} | FAIL: ${FAIL_COUNT}"
echo " Evidencia guardada en: ${LOG_FILE}"
echo "========================================================================"

[ "${FAIL_COUNT}" -eq 0 ]
