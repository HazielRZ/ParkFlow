#!/usr/bin/env bash
set -euo pipefail

PRIMARY_HOST="${PRIMARY_HOST:-172.28.0.10}"
PRIMARY_PORT="${PRIMARY_PORT:-5432}"
REPL_USER="${REPL_USER:-repl_pf}"
REPL_SLOT_NAME="${REPL_SLOT_NAME:-slot_replica}"
APP_NAME="${APP_NAME:-pg_standby}"
PGDATA="${PGDATA:-/var/lib/postgresql/data}"

TABLESPACES=(
    ts_prod
    ts_analytics
    ts_hist
    ts_idx
    ts_cuota_a
    ts_cuota_b
)

mkdir -p /tablespaces
for ts in "${TABLESPACES[@]}"; do
    ts_dir="/tablespaces/${ts}"
    mkdir -p "${ts_dir}"
    rmdir "${ts_dir}/lost+found" 2>/dev/null || true
    chown 999:999 "${ts_dir}" || true
    chmod 0700 "${ts_dir}" || true
done

if [ -d /backups ]; then
    mkdir -p /backups/wal_archive 2>/dev/null || true
    chown -R 999:999 /backups 2>/dev/null || true
fi

mkdir -p "${PGDATA}" /var/run/postgresql
chown -R 999:999 "${PGDATA}" /var/run/postgresql
chmod 0700 "${PGDATA}"

if [ ! -s "${PGDATA}/PG_VERSION" ]; then
    if [ -z "${REPL_PF_PASSWORD:-}" ]; then
        echo "[parkflow-standby] ERROR: REPL_PF_PASSWORD no está definido." >&2
        exit 1
    fi

    echo "[parkflow-standby] Esperando a ${PRIMARY_HOST}:${PRIMARY_PORT}..."
    until gosu postgres pg_isready -h "${PRIMARY_HOST}" -p "${PRIMARY_PORT}" -U "${POSTGRES_USER:-postgres}" >/dev/null 2>&1; do
        sleep 2
    done

    # Limpiar directorio de datos si contiene archivos residuales antes de pg_basebackup.
    find "${PGDATA}" -mindepth 1 -delete

    echo "[parkflow-standby] Ejecutando pg_basebackup desde ${PRIMARY_HOST}:${PRIMARY_PORT} (slot=${REPL_SLOT_NAME})..."
    PGPASSWORD="${REPL_PF_PASSWORD}" gosu postgres pg_basebackup \
        -h "${PRIMARY_HOST}" \
        -p "${PRIMARY_PORT}" \
        -U "${REPL_USER}" \
        -D "${PGDATA}" \
        -Fp \
        -Xs \
        -P \
        -R \
        -S "${REPL_SLOT_NAME}"

    auto_conf="${PGDATA}/postgresql.auto.conf"
    if [ -f "${auto_conf}" ]; then
        python3 - "${auto_conf}" "${APP_NAME}" <<'PYEOF'
import sys

path = sys.argv[1]
app_name = sys.argv[2]

with open(path, "r", encoding="utf-8") as fh:
    lines = fh.readlines()

cleaned = []
for line in lines:
    stripped = line.strip()
    if stripped.startswith("synchronous_standby_names"):
        continue
    if stripped.startswith("primary_conninfo") and "application_name=" not in stripped:
        if stripped.endswith("'"):
            line = stripped[:-1] + f" application_name={app_name}'\n"
    cleaned.append(line)

cleaned.append("synchronous_standby_names = ''\n")

with open(path, "w", encoding="utf-8", newline="\n") as fh:
    fh.writelines(cleaned)
PYEOF
        chown 999:999 "${auto_conf}"
        chmod 0600 "${auto_conf}"
    fi

    chmod 0700 "${PGDATA}"
fi

gosu postgres /usr/local/bin/pg-role-healthcheck.py &

exec gosu postgres postgres "$@"
