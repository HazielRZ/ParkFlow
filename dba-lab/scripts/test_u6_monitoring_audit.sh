#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Pruebas Automatizadas Unidad 6 (Monitoreo Prometheus/Grafana y Auditoría)
# Genera evidencia con marcas de tiempo en /dba-lab/evidencias/u6_<fecha>.log

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${LAB_DIR}/.env"
EVIDENCIAS_DIR="${LAB_DIR}/evidencias"
METRICS_FILE="${LAB_DIR}/backups/metrics/backup_status.prom"
TIMESTAMP_FILE="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${EVIDENCIAS_DIR}/u6_${TIMESTAMP_FILE}.log"

PRIMARY_CONTAINER="${PRIMARY_CONTAINER:-pf-pg-primary}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://127.0.0.1:9090}"
GRAFANA_URL="${GRAFANA_URL:-http://127.0.0.1:3000}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "[ERROR] No se encontró ${ENV_FILE}." >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

PG_SUPER="${POSTGRES_SUPERUSER:-postgres}"
for v in POSTGRES_SUPERUSER_PASSWORD APP_PF_PASSWORD AUDIT_PF_PASSWORD GRAFANA_ADMIN_PASSWORD; do
    if [ -z "${!v:-}" ] || [[ "${!v}" == CHANGE_ME_* ]]; then
        echo "[ERROR] Variable ${v} no configurada en .env" >&2
        exit 1
    fi
done

mkdir -p "${EVIDENCIAS_DIR}" "$(dirname "${METRICS_FILE}")"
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
echo "# ParkFlow ABD — Bitácora de Evidencias UNIDAD 6 (Observabilidad/Audit)"
echo "# Inicio: $(date -Iseconds) | Log: ${LOG_FILE}"
echo "########################################################################"

# U6-01: Verificar targets UP en Prometheus, reglas de alerta cargadas y Grafana /api/health
print_header "U6-01" "prometheus / grafana" "Todos los targets (postgres-primary, postgres-replica, node-exporter) UP, 5 reglas activas y Grafana healthy"
targets_json=$(curl -fsS "${PROMETHEUS_URL}/api/v1/targets")
rules_json=$(curl -fsS "${PROMETHEUS_URL}/api/v1/rules")
grafana_health=$(curl -fsS "${GRAFANA_URL}/api/health")

set +e
u6_01_summary=$(python3 - "${targets_json}" "${rules_json}" "${grafana_health}" <<'PYEOF'
import json, sys
targets = json.loads(sys.argv[1])["data"]["activeTargets"]
rules_groups = json.loads(sys.argv[2])["data"]["groups"]
graf = json.loads(sys.argv[3])

up_jobs = sorted(f"{t['labels'].get('job')}={t['health']}" for t in targets)
rule_names = sorted(r["name"] for g in rules_groups for r in g.get("rules", []))
print("TARGETS:", ", ".join(up_jobs))
print("RULES:", ", ".join(rule_names))
print("GRAFANA:", graf.get("database"))

all_up = all(t.get("health") == "up" for t in targets) and len(targets) >= 4
all_rules = len(rule_names) >= 5
graf_ok = graf.get("database") == "ok"
sys.exit(0 if (all_up and all_rules and graf_ok) else 1)
PYEOF
)
u6_01_rc=$?
set -e
echo "${u6_01_summary}"

if [ "${u6_01_rc}" -eq 0 ]; then
    record_result "PASS" "U6-01" "Prometheus scraping activo (4+ targets UP, 5 reglas cargadas) y Grafana saludable."
else
    record_result "FAIL" "U6-01" "Alguno de los targets o servicios de observabilidad no respondió UP."
fi

# U6-02: Línea base de métricas PromQL (pg_up, conexiones %, lag réplica, uso tablespaces %, edad respaldo)
print_header "U6-02" "prometheus PromQL" "Métricas de línea base disponibles para disponibilidad, conexiones, lag, tablespaces y edad de respaldo"
set +e
promql_out=$(python3 - "${PROMETHEUS_URL}" <<'PYEOF'
import json, sys, urllib.parse, urllib.request

base = sys.argv[1].rstrip("/")
queries = {
    "pg_up": "pg_up",
    "conexiones_pct": "(sum by (node) (pg_stat_activity_count) / clamp_min(sum by (node) (pg_settings_max_connections), 1)) * 100",
    "replica_lag_s": "pg_replication_lag",
    "tablespaces_pct": '(1 - (node_filesystem_avail_bytes{mountpoint=~"/tablespaces/ts_.*"} / clamp_min(node_filesystem_size_bytes{mountpoint=~"/tablespaces/ts_.*"}, 1))) * 100',
    "backup_age_h": "(time() - parkflow_last_backup_timestamp_seconds) / 3600",
}

missing = []
for name, expr in queries.items():
    url = f"{base}/api/v1/query?query={urllib.parse.quote(expr)}"
    with urllib.request.urlopen(url, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("data", {}).get("result", [])
    if not results:
        missing.append(name)
        print(f"  {name}: SIN DATOS")
    else:
        formatted = []
        for r in results:
            lbl = r["metric"].get("node") or r["metric"].get("mountpoint") or r["metric"].get("job") or "global"
            val = float(r["value"][1])
            formatted.append(f"{lbl}={val:.3f}")
        print(f"  {name}: {', '.join(formatted)}")

sys.exit(1 if missing else 0)
PYEOF
)
u6_02_rc=$?
set -e
echo "${promql_out}"

if [ "${u6_02_rc}" -eq 0 ]; then
    record_result "PASS" "U6-02" "Línea base PromQL completa en los 5 ejes de Unidad 6."
else
    record_result "FAIL" "U6-02" "Alguna métrica PromQL de línea base no devolvió series."
fi

# U6-03: Prueba de disparo de alerta PostgresBackupTooOld (> 24h) mediante textfile collector
print_header "U6-03" "node-exporter + prometheus" "Simular respaldo de hace 48h en backup_status.prom dispara alerta PostgresBackupTooOld en Prometheus"
backup_orig=""
if [ -f "${METRICS_FILE}" ]; then
    backup_orig=$(cat "${METRICS_FILE}")
fi

old_epoch=$(( $(date +%s) - 172800 ))
cat > "${METRICS_FILE}.tmp" <<EOF
# HELP parkflow_last_backup_timestamp_seconds Epoch del ultimo respaldo exitoso de ParkFlow
# TYPE parkflow_last_backup_timestamp_seconds gauge
parkflow_last_backup_timestamp_seconds ${old_epoch}
EOF
chmod 0644 "${METRICS_FILE}.tmp"
mv -f "${METRICS_FILE}.tmp" "${METRICS_FILE}"

echo "[$(date -Iseconds)] Esperando evaluación de alerta PostgresBackupTooOld (hasta 50s)..."
alert_state="none"
for _ in $(seq 1 10); do
    sleep 5
    alert_state=$(python3 - "${PROMETHEUS_URL}" <<'PYEOF'
import json, sys, urllib.request
with urllib.request.urlopen(f"{sys.argv[1]}/api/v1/alerts", timeout=5) as resp:
    alerts = json.loads(resp.read().decode("utf-8"))["data"]["alerts"]
for a in alerts:
    if a.get("labels", {}).get("alertname") == "PostgresBackupTooOld":
        print(a.get("state", "unknown"))
        sys.exit(0)
print("none")
PYEOF
)
    echo "Estado observado de PostgresBackupTooOld: ${alert_state}"
    if [ "${alert_state}" = "firing" ]; then
        break
    fi
done

# Restaurar timestamp actual para dejar el entorno sano
if [ -n "${backup_orig}" ]; then
    printf '%s\n' "${backup_orig}" > "${METRICS_FILE}.tmp"
else
    cat > "${METRICS_FILE}.tmp" <<EOF
# HELP parkflow_last_backup_timestamp_seconds Epoch del ultimo respaldo exitoso de ParkFlow
# TYPE parkflow_last_backup_timestamp_seconds gauge
parkflow_last_backup_timestamp_seconds $(date +%s)
EOF
fi
chmod 0644 "${METRICS_FILE}.tmp"
mv -f "${METRICS_FILE}.tmp" "${METRICS_FILE}"

if [ "${alert_state}" = "firing" ] || [ "${alert_state}" = "pending" ]; then
    record_result "PASS" "U6-03" "Alerta PostgresBackupTooOld detectada en estado '${alert_state}' y restaurada."
else
    record_result "FAIL" "U6-03" "La alerta PostgresBackupTooOld no se activó dentro de la ventana esperada."
fi

# U6-04: Auditoría integral (trigger JSONB SECURITY DEFINER + inmutabilidad + trazas pgaudit)
print_header "U6-04" "app_pf / audit_pf / pgaudit" "UPDATE en cajones queda registrado en audit.bitacora_cambios; DELETE en bitácora bloqueado; pgaudit emite trazas AUDIT:"
before_audit_id=$(docker exec -e PGPASSWORD="${AUDIT_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
    psql -h 127.0.0.1 -U audit_pf -d parkflow_prod -Atqc "SELECT COALESCE(MAX(id), 0) FROM audit.bitacora_cambios;")

docker exec -e PGPASSWORD="${APP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
    psql -h 127.0.0.1 -p 5432 -U app_pf -d parkflow_prod -v ON_ERROR_STOP=1 -Atqc \
    "UPDATE public.cajones SET estado = 'En maniobra', iou_ratio = 0.370 WHERE id = 2;" >/dev/null

audit_row=$(docker exec -e PGPASSWORD="${AUDIT_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
    psql -h 127.0.0.1 -U audit_pf -d parkflow_prod -Atqc \
    "SELECT id || ' | ' || usuario || ' | ' || tabla || ' | ' || accion || ' | ' || (valor_nuevo->>'estado') FROM audit.bitacora_cambios WHERE id > ${before_audit_id} ORDER BY id DESC LIMIT 1;")
echo "Nuevo registro en audit.bitacora_cambios: ${audit_row}"

set +e
del_err=$(docker exec -e PGPASSWORD="${APP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
    psql -h 127.0.0.1 -U app_pf -d parkflow_prod -Atqc "DELETE FROM audit.bitacora_cambios;" 2>&1)
del_rc=$?
set -e
echo "Intento DELETE en bitacora como app_pf (rc=${del_rc}): ${del_err}"

# Generar un evento DDL inocuo temporal para garantizar traza reciente de pgaudit en stderr
docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc \
    "CREATE TABLE IF NOT EXISTS public._pgaudit_probe_u6 (id int); DROP TABLE IF EXISTS public._pgaudit_probe_u6;" >/dev/null
pgaudit_hits=$(docker logs --tail 50 "${PRIMARY_CONTAINER}" 2>&1 | grep -c "AUDIT:" || true)
echo "Trazas pgaudit ('AUDIT:') detectadas en logs recientes: ${pgaudit_hits}"

if echo "${audit_row}" | grep -q "app_pf | cajones | UPDATE | En maniobra" && [ "${del_rc}" -ne 0 ] && [ "${pgaudit_hits}" -ge 1 ]; then
    record_result "PASS" "U6-04" "Auditoría JSONB inmutable y trazas DDL de pgaudit verificadas."
else
    record_result "FAIL" "U6-04" "Fallo en verificación de bitácora o pgaudit."
fi

echo ""
echo "========================================================================"
echo " RESUMEN UNIDAD 6 | PASS: ${PASS_COUNT} | FAIL: ${FAIL_COUNT}"
echo " Evidencia guardada en: ${LOG_FILE}"
echo "========================================================================"

[ "${FAIL_COUNT}" -eq 0 ]
