#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Pruebas Automatizadas Unidad 5 (HA, Failover/pg_rewind, Backups, PITR, Migración PG17)
# Uso:
#   ./scripts/test_u5_ha_backup_pitr_mig.sh [all|a|b|c|d|e]
# Genera evidencia con marcas de tiempo en /dba-lab/evidencias/u5_<fecha>.log

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${LAB_DIR}/.env"
EVIDENCIAS_DIR="${LAB_DIR}/evidencias"
TIMESTAMP_FILE="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="${EVIDENCIAS_DIR}/u5_${TIMESTAMP_FILE}.log"

PRIMARY_CONTAINER="${PRIMARY_CONTAINER:-pf-pg-primary}"
MIRROR_CONTAINER="${MIRROR_CONTAINER:-pf-pg-mirror}"
REPLICA_CONTAINER="${REPLICA_CONTAINER:-pf-pg-replica}"
RECOVERY_CONTAINER="${RECOVERY_CONTAINER:-pf-pg-recovery}"
MIGRATE_CONTAINER="${MIGRATE_CONTAINER:-pf-pg-migrate}"
PG_IMAGE="${PG_IMAGE:-parkflow-pg16-pgaudit:local}"

if [ ! -f "${ENV_FILE}" ]; then
    echo "[ERROR] No se encontró ${ENV_FILE}." >&2
    exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

PG_SUPER="${POSTGRES_SUPERUSER:-postgres}"
for v in POSTGRES_SUPERUSER_PASSWORD APP_PF_PASSWORD REPL_PF_PASSWORD BACKUP_PF_PASSWORD; do
    if [ -z "${!v:-}" ] || [[ "${!v}" == CHANGE_ME_* ]]; then
        echo "[ERROR] Variable ${v} no configurada en .env" >&2
        exit 1
    fi
done

mkdir -p "${EVIDENCIAS_DIR}" "${LAB_DIR}/backups/dumps" "${LAB_DIR}/backups/wal_archive" "${LAB_DIR}/backups/metrics"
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

get_volume_name() {
    local container="$1"
    local dest="$2"
    docker inspect -f "{{range .Mounts}}{{if eq .Destination \"${dest}\"}}{{.Name}}{{end}}{{end}}" "${container}"
}

get_network_name() {
    local container="$1"
    docker inspect -f '{{range $k,$v := .NetworkSettings.Networks}}{{$k}}{{end}}' "${container}" | awk '{print $1}'
}

wait_pg_ready() {
    local container="$1"
    local tries="${2:-30}"
    for _ in $(seq 1 "${tries}"); do
        if docker exec "${container}" pg_isready -U "${PG_SUPER}" -d postgres >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

rewind_container_to_source() {
    local target_container="$1"
    local source_host="$2"
    local slot_name="$3"
    local app_name="$4"
    local net_name="$5"
    local vol_data
    vol_data=$(get_volume_name "${target_container}" "/var/lib/postgresql/data")

    echo "[INFO] Ejecutando pg_rewind en volumen ${vol_data} hacia ${source_host}..."
    docker stop "${target_container}" >/dev/null
    docker run --rm --network "${net_name}" \
        -v "${vol_data}:/var/lib/postgresql/data" \
        -e PGPASSWORD="${POSTGRES_SUPERUSER_PASSWORD}" \
        -e REPL_PASS="${REPL_PF_PASSWORD}" \
        -e SRC_HOST="${source_host}" \
        -e SLOT_NAME="${slot_name}" \
        -e APP_NAME="${app_name}" \
        --user 999:999 \
        "${PG_IMAGE}" \
        bash -c '
            set -euo pipefail
            pg_rewind --target-pgdata=/var/lib/postgresql/data \
                --source-server="host=${SRC_HOST} port=5432 user='"${PG_SUPER}"' dbname=postgres"
            touch /var/lib/postgresql/data/standby.signal
            python3 - <<PYEOF
import os
path = "/var/lib/postgresql/data/postgresql.auto.conf"
with open(path, "r", encoding="utf-8") as fh:
    lines = [
        l for l in fh.readlines()
        if not l.strip().startswith(("primary_conninfo", "primary_slot_name", "synchronous_standby_names"))
    ]
src = os.environ["SRC_HOST"]
pw = os.environ["REPL_PASS"]
app = os.environ["APP_NAME"]
slot = os.environ["SLOT_NAME"]
lines.append(f"primary_conninfo = \x27host={src} port=5432 user=repl_pf password={pw} application_name={app}\x27\n")
if slot:
    lines.append(f"primary_slot_name = \x27{slot}\x27\n")
lines.append("synchronous_standby_names = \x27\x27\n")
with open(path, "w", encoding="utf-8", newline="\n") as fh:
    fh.writelines(lines)
PYEOF
            chmod 0700 /var/lib/postgresql/data
        '
    docker start "${target_container}" >/dev/null
    wait_pg_ready "${target_container}" 30
}

# (a) Falla y resincronización de pg-mirror (standby síncrono)
test_u5_a_mirror_sync() {
    print_header "U5-A" "${PG_SUPER} / docker" "Detener pg-mirror suspende su sesión sync; al reiniciar resincroniza automáticamente como streaming/sync"
    echo "Estado inicial en pg_stat_replication:"
    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -c \
        "SELECT application_name, client_addr, state, sync_state FROM pg_stat_replication ORDER BY application_name;"

    echo "[$(date -Iseconds)] Deteniendo ${MIRROR_CONTAINER}..."
    docker stop "${MIRROR_CONTAINER}" >/dev/null
    sleep 3

    during_stop=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc \
        "SELECT COALESCE(string_agg(application_name, ','), 'ninguna') FROM pg_stat_replication;")
    echo "Réplicas activas durante caída de pg-mirror: ${during_stop}"

    t_start=$(date +%s)
    echo "[$(date -Iseconds)] Reactivando ${MIRROR_CONTAINER}..."
    docker start "${MIRROR_CONTAINER}" >/dev/null

    synced=false
    for _ in $(seq 1 30); do
        sync_row=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc \
            "SELECT state || ':' || sync_state FROM pg_stat_replication WHERE application_name = 'pg_mirror';" || true)
        if [ "${sync_row}" = "streaming:sync" ]; then
            synced=true
            break
        fi
        sleep 1
    done
    t_end=$(date +%s)
    resync_s=$((t_end - t_start))

    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -c \
        "SELECT application_name, client_addr, state, sync_state FROM pg_stat_replication ORDER BY application_name;"

    if [ "${synced}" = true ] && ! echo "${during_stop}" | grep -q "pg_mirror"; then
        record_result "PASS" "U5-A" "pg-mirror cayó y resincronizó a streaming:sync en ${resync_s}s."
    else
        record_result "FAIL" "U5-A" "No se pudo validar caída/resincronización síncrona de pg-mirror."
    fi
}

# (b) Desconexión de red, promoción de pg-replica, prueba de escritura por HAProxy y pg_rewind
test_u5_b_failover_rewind() {
    print_header "U5-B" "app_pf / ${PG_SUPER}" "Desconexión de pg-primary -> promoción de pg-replica -> HAProxy apunta a 172.28.0.12 -> escritura OK -> pg_rewind y retorno limpio"

    local docker_net
    docker_net=$(get_network_name "${PRIMARY_CONTAINER}")
    echo "Red Docker detectada: ${docker_net}"

    local t_incidente
    t_incidente=$(date +%s)
    echo "[$(date -Iseconds)] Desconectando ${PRIMARY_CONTAINER} de ${docker_net}..."
    docker network disconnect "${docker_net}" "${PRIMARY_CONTAINER}"

    echo "[$(date -Iseconds)] Promoviendo ${REPLICA_CONTAINER} a primario..."
    docker exec -u postgres "${REPLICA_CONTAINER}" pg_ctl -D /var/lib/postgresql/data promote
    for _ in $(seq 1 20); do
        if [ "$(docker exec "${REPLICA_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "SELECT pg_is_in_recovery();")" = "f" ]; then
            break
        fi
        sleep 1
    done

    # Esperar conmutación de HAProxy al nuevo primario 172.28.0.12
    local haproxy_ip=""
    for _ in $(seq 1 20); do
        haproxy_ip=$(docker exec -e PGPASSWORD="${APP_PF_PASSWORD}" "${REPLICA_CONTAINER}" \
            psql -h 172.28.0.20 -p 5432 -U app_pf -d parkflow_prod -Atqc \
            "SELECT host(inet_server_addr());" 2>/dev/null || true)
        if [ "${haproxy_ip}" = "172.28.0.12" ]; then
            break
        fi
        sleep 1
    done
    local t_failover_ok
    t_failover_ok=$(date +%s)
    local rto_infra=$((t_failover_ok - t_incidente))
    echo "HAProxy ahora responde desde IP=${haproxy_ip} (RTO failover=${rto_infra}s)"

    local write_hist_id
    write_hist_id=$(docker exec -e PGPASSWORD="${APP_PF_PASSWORD}" "${REPLICA_CONTAINER}" \
        psql -h 172.28.0.20 -p 5432 -U app_pf -d parkflow_prod -Atqc \
        "INSERT INTO public.historial_ocupacion (cajon_id, zona_id, estado, franja_horaria, porcentaje_zona, confianza, iou_ratio, tipo_vehiculo, fuente) VALUES (1, 1, 'Ocupado', 'Matutino', 55.00, 0.970, 0.850, 'car', 'manual') RETURNING id;")
    echo "Escritura confirmada vía HAProxy tras failover: historial_id=${write_hist_id}"

    echo "[$(date -Iseconds)] Reconectando ${PRIMARY_CONTAINER} a ${docker_net} (172.28.0.10)..."
    docker network connect --ip 172.28.0.10 "${docker_net}" "${PRIMARY_CONTAINER}"

    # Asegurar que el nuevo primario 172.28.0.12 tenga rol/slot para aceptar pg_rewind
    rewind_container_to_source "${PRIMARY_CONTAINER}" "172.28.0.12" "" "pg_primary_rewound" "${docker_net}"
    primary_recovery_after_rewind=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "SELECT pg_is_in_recovery();")
    echo "pg_is_in_recovery() en ${PRIMARY_CONTAINER} tras pg_rewind = ${primary_recovery_after_rewind}"

    # Switchback controlado para dejar la topología nominal (172.28.0.10 = primary) lista para pruebas c, d, e y U6
    echo "[$(date -Iseconds)] Ejecutando switchback controlado para restaurar ${PRIMARY_CONTAINER} (172.28.0.10) como primario nominal..."
    docker stop "${REPLICA_CONTAINER}" >/dev/null
    docker exec -u postgres "${PRIMARY_CONTAINER}" pg_ctl -D /var/lib/postgresql/data promote
    for _ in $(seq 1 20); do
        if [ "$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "SELECT pg_is_in_recovery();")" = "f" ]; then
            break
        fi
        sleep 1
    done
    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc \
        "ALTER SYSTEM SET synchronous_standby_names = 'FIRST 1 (pg_mirror)'; SELECT pg_reload_conf();" >/dev/null

    rewind_container_to_source "${MIRROR_CONTAINER}" "172.28.0.10" "slot_mirror" "pg_mirror" "${docker_net}"
    rewind_container_to_source "${REPLICA_CONTAINER}" "172.28.0.10" "slot_replica" "pg_replica" "${docker_net}"
    sleep 3

    restored_ip=$(docker exec -e PGPASSWORD="${APP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
        psql -h 172.28.0.20 -p 5432 -U app_pf -d parkflow_prod -Atqc "SELECT host(inet_server_addr());" 2>/dev/null || true)
    echo "HAProxy restaurado hacia IP=${restored_ip}"

    if [ "${haproxy_ip}" = "172.28.0.12" ] && [ -n "${write_hist_id}" ] && [ "${primary_recovery_after_rewind}" = "t" ] && [ "${restored_ip}" = "172.28.0.10" ]; then
        record_result "PASS" "U5-B" "Failover a pg-replica (${rto_infra}s), escritura (${write_hist_id}), pg_rewind y switchback a 172.28.0.10 completados."
    else
        record_result "FAIL" "U5-B" "Fallo en alguna etapa de failover/pg_rewind/switchback."
    fi
}

# (c) Respaldos lógicos (pg_dump -Fc) y físicos (pg_basebackup + WAL)
test_u5_c_backups() {
    print_header "U5-C" "backup_pf" "pg_dump -Fc de ambas bases validado con pg_restore -l, pg_basebackup -Ft + pg_switch_wal y métrica .prom actualizada"

    local dump_prod="/backups/dumps/parkflow_prod_latest.dump"
    local dump_analytics="/backups/dumps/parkflow_analytics_latest.dump"

    echo "[$(date -Iseconds)] Ejecutando pg_dump -Fc sobre parkflow_prod y parkflow_analytics..."
    docker exec -e PGPASSWORD="${BACKUP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
        pg_dump -h 127.0.0.1 -U backup_pf -Fc -f "${dump_prod}" parkflow_prod
    docker exec -e PGPASSWORD="${BACKUP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
        pg_dump -h 127.0.0.1 -U backup_pf -Fc -f "${dump_analytics}" parkflow_analytics

    local toc_prod toc_analytics
    toc_prod=$(docker exec "${PRIMARY_CONTAINER}" pg_restore -l "${dump_prod}" | wc -l)
    toc_analytics=$(docker exec "${PRIMARY_CONTAINER}" pg_restore -l "${dump_analytics}" | wc -l)
    echo "Objetos listados con pg_restore -l: parkflow_prod=${toc_prod}, parkflow_analytics=${toc_analytics}"

    echo "[$(date -Iseconds)] Ejecutando pg_basebackup físico (-Ft -X stream)..."
    docker exec "${PRIMARY_CONTAINER}" bash -c "rm -rf /backups/basebackup_latest && mkdir -p /backups/basebackup_latest && chown 999:999 /backups/basebackup_latest"
    docker exec -u postgres -e PGPASSWORD="${BACKUP_PF_PASSWORD}" "${PRIMARY_CONTAINER}" \
        pg_basebackup -h 127.0.0.1 -U backup_pf -D /backups/basebackup_latest -Ft -Xs -P

    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "CHECKPOINT; SELECT pg_switch_wal();"
    sleep 2
    local wal_count
    wal_count=$(docker exec "${PRIMARY_CONTAINER}" bash -c "ls -1 /backups/wal_archive | wc -l")
    echo "Segmentos WAL archivados en /backups/wal_archive: ${wal_count}"

    # Actualizar métrica textfile de forma atómica para Prometheus/Grafana
    local now_epoch
    now_epoch=$(date +%s)
    cat > "${LAB_DIR}/backups/metrics/backup_status.prom.tmp" <<EOF
# HELP parkflow_last_backup_timestamp_seconds Epoch del ultimo respaldo exitoso de ParkFlow
# TYPE parkflow_last_backup_timestamp_seconds gauge
parkflow_last_backup_timestamp_seconds ${now_epoch}
EOF
    chmod 0644 "${LAB_DIR}/backups/metrics/backup_status.prom.tmp"
    mv -f "${LAB_DIR}/backups/metrics/backup_status.prom.tmp" "${LAB_DIR}/backups/metrics/backup_status.prom"

    if [ "${toc_prod}" -gt 10 ] && [ "${toc_analytics}" -gt 3 ] && [ "${wal_count}" -ge 1 ]; then
        record_result "PASS" "U5-C" "Dumps validados (TOC prod=${toc_prod}, analytics=${toc_analytics}), pg_basebackup físico y ${wal_count} WAL archivados."
    else
        record_result "FAIL" "U5-C" "Validación incompleta de respaldos lógicos o físicos."
    fi
}

# (d) Simulación de DELETE accidental y Point-In-Time Recovery (PITR) en pg-recovery
test_u5_d_pitr() {
    print_header "U5-D" "${PG_SUPER} / pg-recovery" "DELETE accidental en tabla de control -> PITR en pg-recovery recupera las 5 filas perdidas al instante T_TARGET"

    if [ ! -f "${LAB_DIR}/backups/basebackup_latest/base.tar" ]; then
        echo "[INFO] No existe basebackup previo; ejecutando test_u5_c_backups primero..."
        test_u5_c_backups
    fi

    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -v ON_ERROR_STOP=1 <<'EOSQL'
DROP TABLE IF EXISTS public.pitr_control_u5;
CREATE TABLE public.pitr_control_u5 (
    id SERIAL PRIMARY KEY,
    etiqueta TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT NOW()
) TABLESPACE ts_prod;
INSERT INTO public.pitr_control_u5 (etiqueta)
VALUES ('registro-pitr-1'), ('registro-pitr-2'), ('registro-pitr-3'), ('registro-pitr-4'), ('registro-pitr-5');
CHECKPOINT;
SELECT pg_switch_wal();
EOSQL

    sleep 2
    local t_target
    t_target=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc \
        "SELECT to_char(clock_timestamp() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.MS+00');")
    echo "Marca de tiempo segura capturada (T_TARGET UTC): ${t_target}"

    sleep 2
    echo "[$(date -Iseconds)] Simulando DELETE accidental en ${PRIMARY_CONTAINER}..."
    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -v ON_ERROR_STOP=1 <<'EOSQL'
DELETE FROM public.pitr_control_u5;
SELECT pg_switch_wal();
EOSQL
    sleep 2

    local count_primary_after_del
    count_primary_after_del=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc "SELECT COUNT(*) FROM public.pitr_control_u5;")
    echo "Filas en primario tras DELETE accidental: ${count_primary_after_del}"

    echo "[$(date -Iseconds)] Preparando restauración PITR en ${RECOVERY_CONTAINER}..."
    (cd "${LAB_DIR}" && docker compose --profile recovery stop pg-recovery >/dev/null 2>&1 || true)
    (cd "${LAB_DIR}" && docker compose --profile recovery rm -f pg-recovery >/dev/null 2>&1 || true)

    local rec_data_vol rec_ts_vol
    rec_data_vol=$(docker volume ls -q --filter "name=pg_recovery_data" | head -n 1)
    rec_ts_vol=$(docker volume ls -q --filter "name=pg_recovery_ts" | head -n 1)
    if [ -z "${rec_data_vol}" ] || [ -z "${rec_ts_vol}" ]; then
        (cd "${LAB_DIR}" && docker compose --profile recovery create pg-recovery >/dev/null)
        rec_data_vol=$(get_volume_name "${RECOVERY_CONTAINER}" "/var/lib/postgresql/data")
        rec_ts_vol=$(get_volume_name "${RECOVERY_CONTAINER}" "/tablespaces")
    fi

    docker run --rm \
        -v "${rec_data_vol}:/var/lib/postgresql/data" \
        -v "${rec_ts_vol}:/tablespaces" \
        -v "${LAB_DIR}/backups:/backups:ro" \
        -e PITR_TARGET="${t_target}" \
        --user 999:999 \
        "${PG_IMAGE}" \
        bash -c '
            set -euo pipefail
            find /var/lib/postgresql/data -mindepth 1 -delete
            find /tablespaces -mindepth 1 -delete
            tar -xf /backups/basebackup_latest/base.tar -C /var/lib/postgresql/data
            if [ -f /var/lib/postgresql/data/tablespace_map ]; then
                while read -r ts_oid ts_path; do
                    [ -z "${ts_oid}" ] && continue
                    mkdir -p "${ts_path}"
                    chmod 0700 "${ts_path}"
                    tar -xf "/backups/basebackup_latest/${ts_oid}.tar" -C "${ts_path}"
                done < /var/lib/postgresql/data/tablespace_map
            fi
            if [ -f /backups/basebackup_latest/pg_wal.tar ]; then
                mkdir -p /var/lib/postgresql/data/pg_wal
                tar -xf /backups/basebackup_latest/pg_wal.tar -C /var/lib/postgresql/data/pg_wal
            fi
            touch /var/lib/postgresql/data/recovery.signal
            python3 - <<PYEOF
import os
path = "/var/lib/postgresql/data/postgresql.auto.conf"
with open(path, "r", encoding="utf-8") as fh:
    lines = [
        l for l in fh.readlines()
        if not l.strip().startswith(("restore_command", "recovery_target_time", "recovery_target_action", "synchronous_standby_names", "primary_conninfo", "primary_slot_name"))
    ]
target = os.environ["PITR_TARGET"]
lines.append("restore_command = \x27cp /backups/wal_archive/%f %p\x27\n")
lines.append(f"recovery_target_time = \x27{target}\x27\n")
lines.append("recovery_target_action = \x27promote\x27\n")
lines.append("synchronous_standby_names = \x27\x27\n")
with open(path, "w", encoding="utf-8", newline="\n") as fh:
    fh.writelines(lines)
PYEOF
            chmod 0700 /var/lib/postgresql/data
        '

    (cd "${LAB_DIR}" && docker compose --profile recovery up -d pg-recovery >/dev/null)
    wait_pg_ready "${RECOVERY_CONTAINER}" 40
    for _ in $(seq 1 30); do
        if [ "$(docker exec "${RECOVERY_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "SELECT pg_is_in_recovery();" 2>/dev/null || echo t)" = "f" ]; then
            break
        fi
        sleep 1
    done

    local count_pitr_recovered
    count_pitr_recovered=$(docker exec "${RECOVERY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc "SELECT COUNT(*) FROM public.pitr_control_u5;")
    echo "Filas recuperadas en ${RECOVERY_CONTAINER} mediante PITR (${t_target}): ${count_pitr_recovered}"

    # Limpieza ordenada en primario y detener nodo temporal de recuperación
    docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc "DROP TABLE IF EXISTS public.pitr_control_u5;" >/dev/null
    (cd "${LAB_DIR}" && docker compose --profile recovery stop pg-recovery >/dev/null)

    if [ "${count_primary_after_del}" = "0" ] && [ "${count_pitr_recovered}" = "5" ]; then
        record_result "PASS" "U5-D" "PITR restauró exactamente 5/5 registros borrados accidentalmente hasta T_TARGET=${t_target}."
    else
        record_result "FAIL" "U5-D" "Conteo inesperado tras PITR (primario=${count_primary_after_del}, recovery=${count_pitr_recovered})."
    fi
}

# (e) Migración lógica a PostgreSQL 17 (pg-migrate) y cotejo de filas
test_u5_e_migration_pg17() {
    print_header "U5-E" "${PG_SUPER} / pg-migrate (PG17)" "Restauración de dumps -Fc en PostgreSQL 17 y cotejo exacto de conteos respecto a PostgreSQL 16"

    if [ ! -f "${LAB_DIR}/backups/dumps/parkflow_prod_latest.dump" ]; then
        test_u5_c_backups
    fi

    echo "[$(date -Iseconds)] Levantando ${MIGRATE_CONTAINER} (PostgreSQL 17)..."
    (cd "${LAB_DIR}" && docker compose --profile migration up -d pg-migrate >/dev/null)
    wait_pg_ready "${MIGRATE_CONTAINER}" 40

    local pg17_ver
    pg17_ver=$(docker exec "${MIGRATE_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -Atqc "SELECT version();")
    echo "Versión destino: ${pg17_ver}"

    # Exportar roles globales sin contraseñas de texto plano e inicializar bases destino en PG17
    docker exec "${PRIMARY_CONTAINER}" pg_dumpall -U "${PG_SUPER}" --globals-only --no-role-passwords | \
        grep -vE "CREATE ROLE ${PG_SUPER}|ALTER ROLE ${PG_SUPER}" | \
        docker exec -i "${MIGRATE_CONTAINER}" psql -U "${PG_SUPER}" -d postgres >/dev/null 2>&1 || true

    docker exec "${MIGRATE_CONTAINER}" psql -U "${PG_SUPER}" -d postgres -v ON_ERROR_STOP=1 <<'EOSQL'
SELECT 'CREATE DATABASE parkflow_prod ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'parkflow_prod')\gexec
SELECT 'CREATE DATABASE parkflow_analytics ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'parkflow_analytics')\gexec
EOSQL

    echo "[$(date -Iseconds)] Restaurando dumps -Fc en PostgreSQL 17 (--clean --if-exists --no-tablespaces)..."
    docker exec "${MIGRATE_CONTAINER}" pg_restore -U "${PG_SUPER}" -d parkflow_prod --clean --if-exists --no-tablespaces --no-owner /backups/dumps/parkflow_prod_latest.dump || true
    docker exec "${MIGRATE_CONTAINER}" pg_restore -U "${PG_SUPER}" -d parkflow_analytics --clean --if-exists --no-tablespaces --no-owner /backups/dumps/parkflow_analytics_latest.dump || true

    local counts_pg16 counts_pg17
    counts_pg16=$(docker exec "${PRIMARY_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc \
        "SELECT (SELECT count(*) FROM zonas) || ',' || (SELECT count(*) FROM cajones) || ',' || (SELECT count(*) FROM usuarios) || ',' || (SELECT count(*) FROM historial_ocupacion) || ',' || (SELECT count(*) FROM audit.bitacora_cambios);")
    counts_pg17=$(docker exec "${MIGRATE_CONTAINER}" psql -U "${PG_SUPER}" -d parkflow_prod -Atqc \
        "SELECT (SELECT count(*) FROM zonas) || ',' || (SELECT count(*) FROM cajones) || ',' || (SELECT count(*) FROM usuarios) || ',' || (SELECT count(*) FROM historial_ocupacion) || ',' || (SELECT count(*) FROM audit.bitacora_cambios);")

    echo "Cotejo (zonas,cajones,usuarios,historial,bitacora) PG16 = ${counts_pg16}"
    echo "Cotejo (zonas,cajones,usuarios,historial,bitacora) PG17 = ${counts_pg17}"

    (cd "${LAB_DIR}" && docker compose --profile migration stop pg-migrate >/dev/null)

    if echo "${pg17_ver}" | grep -q "PostgreSQL 17" && [ "${counts_pg16}" = "${counts_pg17}" ]; then
        record_result "PASS" "U5-E" "Migración a ${pg17_ver} verificada con paridad exacta (${counts_pg17})."
    else
        record_result "FAIL" "U5-E" "Discrepancia en migración PG16 (${counts_pg16}) vs PG17 (${counts_pg17})."
    fi
}

echo "########################################################################"
echo "# ParkFlow ABD — Bitácora de Evidencias UNIDAD 5 (HA/Backups/PITR/Mig)"
echo "# Inicio: $(date -Iseconds) | Modo: ${1:-all} | Log: ${LOG_FILE}"
echo "########################################################################"

MODE="${1:-all}"
case "${MODE}" in
    all)
        test_u5_a_mirror_sync
        test_u5_b_failover_rewind
        test_u5_c_backups
        test_u5_d_pitr
        test_u5_e_migration_pg17
        ;;
    a) test_u5_a_mirror_sync ;;
    b) test_u5_b_failover_rewind ;;
    c) test_u5_c_backups ;;
    d) test_u5_d_pitr ;;
    e) test_u5_e_migration_pg17 ;;
    *)
        echo "Uso: $0 [all|a|b|c|d|e]" >&2
        exit 1
        ;;
esac

echo ""
echo "========================================================================"
echo " RESUMEN UNIDAD 5 | PASS: ${PASS_COUNT} | FAIL: ${FAIL_COUNT}"
echo " Evidencia guardada en: ${LOG_FILE}"
echo "========================================================================"

[ "${FAIL_COUNT}" -eq 0 ]
