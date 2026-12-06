#!/usr/bin/env bash
set -euo pipefail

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

gosu postgres /usr/local/bin/pg-role-healthcheck.py &

exec /usr/local/bin/docker-entrypoint.sh "$@"
