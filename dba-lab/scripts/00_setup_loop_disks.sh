#!/usr/bin/env bash
set -euo pipefail

# ParkFlow ABD Lab — Creación y montaje de discos loop ext4 acotados (Unidad 3)
# Uso:
#   sudo ./scripts/00_setup_loop_disks.sh           # Crea (si no existen) y monta los 6 volúmenes
#   sudo ./scripts/00_setup_loop_disks.sh --setup   # Igual que sin argumentos
#   sudo ./scripts/00_setup_loop_disks.sh --status  # Muestra df -h y losetup -a
#   sudo ./scripts/00_setup_loop_disks.sh --umount  # Desmonta los 6 puntos de montaje

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
STORAGE_DIR="${LAB_DIR}/storage"
BACKUPS_DIR="${LAB_DIR}/backups"

POSTGRES_UID=999
POSTGRES_GID=999

VOLUMES=(
    "ts_prod:200M"
    "ts_analytics:150M"
    "ts_hist:250M"
    "ts_idx:150M"
    "ts_cuota_a:30M"
    "ts_cuota_b:60M"
)

require_root() {
    if [ "${EUID}" -ne 0 ]; then
        echo "[ERROR] Este script requiere privilegios root (ejecuta con sudo)." >&2
        exit 1
    fi
}

setup_disks() {
    require_root
    mkdir -p "${STORAGE_DIR}" "${BACKUPS_DIR}/wal_archive" "${BACKUPS_DIR}/metrics"

    for spec in "${VOLUMES[@]}"; do
        name="${spec%%:*}"
        size="${spec##*:}"
        img_file="${STORAGE_DIR}/${name}.img"
        mnt_dir="${STORAGE_DIR}/${name}"

        mkdir -p "${mnt_dir}"

        if [ ! -f "${img_file}" ]; then
            echo "[INFO] Creando imagen ${img_file} (${size})..."
            truncate -s "${size}" "${img_file}"
            mkfs.ext4 -F -m 0 -L "${name}" "${img_file}" >/dev/null
        else
            echo "[INFO] Imagen existente reutilizada: ${img_file}"
        fi

        if ! mountpoint -q "${mnt_dir}"; then
            echo "[INFO] Montando ${img_file} -> ${mnt_dir}"
            mount -o loop "${img_file}" "${mnt_dir}"
        else
            echo "[INFO] Ya montado: ${mnt_dir}"
        fi

        # PostgreSQL requiere directorio vacío al ejecutar CREATE TABLESPACE
        rmdir "${mnt_dir}/lost+found" 2>/dev/null || true

        chown "${POSTGRES_UID}:${POSTGRES_GID}" "${mnt_dir}"
        chmod 0700 "${mnt_dir}"
        mount --make-shared "${mnt_dir}" 2>/dev/null || true
    done

    chown -R "${POSTGRES_UID}:${POSTGRES_GID}" "${BACKUPS_DIR}"
    chmod 0750 "${BACKUPS_DIR}"
    chmod 0777 "${BACKUPS_DIR}/metrics"
    if [ ! -f "${BACKUPS_DIR}/metrics/backup_status.prom" ]; then
        cat > "${BACKUPS_DIR}/metrics/backup_status.prom" <<EOF
# HELP parkflow_last_backup_timestamp_seconds Epoch del ultimo respaldo exitoso de ParkFlow
# TYPE parkflow_last_backup_timestamp_seconds gauge
parkflow_last_backup_timestamp_seconds $(date +%s)
EOF
        chmod 0644 "${BACKUPS_DIR}/metrics/backup_status.prom"
    fi

    echo ""
    echo "[OK] Volúmenes acotados montados y asignados a UID ${POSTGRES_UID}:${POSTGRES_GID}:"
    df -h "${STORAGE_DIR}"/ts_*
}

status_disks() {
    echo "=== Puntos de montaje en ${STORAGE_DIR} ==="
    for spec in "${VOLUMES[@]}"; do
        name="${spec%%:*}"
        mnt_dir="${STORAGE_DIR}/${name}"
        if mountpoint -q "${mnt_dir}" 2>/dev/null; then
            df -h "${mnt_dir}" | tail -n 1
        else
            echo "NO MONTADO: ${mnt_dir}"
        fi
    done

    echo ""
    echo "=== Dispositivos loop activos ==="
    if command -v losetup >/dev/null 2>&1; then
        losetup -a | grep -F "${STORAGE_DIR}" || echo "(ningún loop activo para ${STORAGE_DIR})"
    else
        echo "losetup no disponible"
    fi
}

umount_disks() {
    require_root
    for spec in "${VOLUMES[@]}"; do
        name="${spec%%:*}"
        mnt_dir="${STORAGE_DIR}/${name}"
        if mountpoint -q "${mnt_dir}" 2>/dev/null; then
            echo "[INFO] Desmontando ${mnt_dir}..."
            umount "${mnt_dir}"
        else
            echo "[INFO] No estaba montado: ${mnt_dir}"
        fi
    done
    echo "[OK] Volúmenes desmontados."
}

case "${1:---setup}" in
    --setup)
        setup_disks
        ;;
    --status)
        status_disks
        ;;
    --umount)
        umount_disks
        ;;
    *)
        echo "Uso: $0 [--setup | --status | --umount]" >&2
        exit 1
        ;;
esac
