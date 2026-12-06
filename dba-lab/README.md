# ParkFlow ABD Docker Lab — Fases 1 y 2

Entorno reproducible de **Administración de Bases de Datos (ABD)** en `/dba-lab`, aislado del código de Ingeniería de Software (`/client-app`, `/api-backend`, `/cv-service`, `/contracts`).

## Topología de Red (`parkflow_net`: `172.28.0.0/24`)

| Servicio | Contenedor | IP Estática | Rol |
| :--- | :--- | :--- | :--- |
| `pg-primary` | `pf-pg-primary` | `172.28.0.10` | Primario PostgreSQL 16 + `pgaudit` + 6 tablespaces acotados |
| `pg-mirror` | `pf-pg-mirror` | `172.28.0.11` | Standby síncrono (`FIRST 1 (pg_mirror)`) |
| `pg-replica` | `pf-pg-replica` | `172.28.0.12` | Standby asíncrono candidato a failover |
| `pg-recovery` | `pf-pg-recovery` | `172.28.0.13` | Perfil `recovery`: nodo aislado para PITR (Unidad 5) |
| `pg-migrate` | `pf-pg-migrate` | `172.28.0.14` | Perfil `migration`: PostgreSQL 17 destino (Unidad 5) |
| `haproxy` | `pf-haproxy` | `172.28.0.20` | Balanceador TCP (`:5432` -> primario activo, `:8404/stats`) |

## Nota importante sobre WSL2 y montajes `loop` (`00_setup_loop_disks.sh`)

1. Ejecuta el laboratorio dentro del **sistema de archivos Linux nativo** de WSL2 (por ejemplo `~/ParkFlow/dba-lab`) o en una VM Linux, **no** sobre rutas `/mnt/c/...`.
2. Tras reiniciar WSL2 o Linux, los montajes `loop` se pierden en memoria; vuelve a ejecutar `sudo ./scripts/00_setup_loop_disks.sh` **antes** de `docker compose up -d` (reutiliza los archivos `.img` sin reformatearlos).

---

## Fase 1: Infraestructura y Volúmenes Acotados

```bash
cd dba-lab
cp .env.example .env
# Edita .env y sustituye todos los valores CHANGE_ME_* por contraseñas reales

chmod +x scripts/00_setup_loop_disks.sh
sudo ./scripts/00_setup_loop_disks.sh
sudo ./scripts/00_setup_loop_disks.sh --status

docker compose up -d --build
docker compose ps
```

---

## Fase 2: Esquema SQL, Roles de Mínimo Privilegio, Auditoría Inmutable y Carga 100k

### 1. Ejecutar la secuencia completa (`01` al `06`)

Puedes aplicar los 6 scripts en orden leyendo automáticamente las contraseñas desde `.env` vía variables `-v` de `psql`:

```bash
chmod +x scripts/01_apply_phase2_sql.sh
./scripts/01_apply_phase2_sql.sh
```

*(Alternativa manual script por script)*:

```bash
set -a && source .env && set +a
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres < sql/01_tablespaces.sql
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v dba_pf_password="$DBA_PF_PASSWORD" \
  -v app_pf_password="$APP_PF_PASSWORD" \
  -v viewer_pf_password="$VIEWER_PF_PASSWORD" \
  -v audit_pf_password="$AUDIT_PF_PASSWORD" \
  -v repl_pf_password="$REPL_PF_PASSWORD" \
  -v backup_pf_password="$BACKUP_PF_PASSWORD" < sql/02_roles_privilegios.sql
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres < sql/03_schema_parkflow.sql
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres < sql/04_audit_triggers.sql
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres < sql/05_seed_100k.sql
docker exec -i pf-pg-primary psql -v ON_ERROR_STOP=1 -U postgres -d postgres < sql/06_indices_mantenimiento.sql
```

### 2. Comandos de Validación de Fase 2

1. **Verificar conteos deterministas y replicación hacia `pg-mirror` y `pg-replica`**:

```bash
# En primario
docker exec -it pf-pg-primary psql -U postgres -d parkflow_prod -c \
  "SELECT (SELECT count(*) FROM zonas) AS zonas,
          (SELECT count(*) FROM cajones) AS cajones,
          (SELECT count(*) FROM usuarios) AS usuarios,
          (SELECT count(*) FROM historial_ocupacion) AS historial,
          (SELECT count(*) FROM audit.bitacora_cambios) AS bitacora;"

# Confirmar que las 100,000 filas ya replicaron en pg-mirror (sync) y pg-replica (async)
docker exec -it pf-pg-mirror psql -U postgres -d parkflow_prod -c "SELECT count(*) FROM historial_ocupacion;"
docker exec -it pf-pg-replica psql -U postgres -d parkflow_prod -c "SELECT count(*) FROM historial_ocupacion;"
```

2. **Verificar restricción de dominio `@morelia.tecnm.mx` y auditoría inmutable con `app_pf`**:

```bash
set -a && source .env && set +a

# Debe FALLAR por ck_usuarios_correo_tecnm:
PGPASSWORD="$APP_PF_PASSWORD" psql -h 127.0.0.1 -p 5432 -U app_pf -d parkflow_prod -c \
  "INSERT INTO usuarios (correo, nombre_completo, password_hash, rol) VALUES ('intruso@gmail.com', 'Externo', 'hash', 'Estudiante');"

# Debe REGISTRAR cambio en audit.bitacora_cambios vía trigger SECURITY DEFINER:
PGPASSWORD="$APP_PF_PASSWORD" psql -h 127.0.0.1 -p 5432 -U app_pf -d parkflow_prod -c \
  "UPDATE cajones SET estado = 'En maniobra', iou_ratio = 0.350 WHERE id = 1;"

# Debe FALLAR por revocación de permisos (inmutabilidad frente a app_pf):
PGPASSWORD="$APP_PF_PASSWORD" psql -h 127.0.0.1 -p 5432 -U app_pf -d parkflow_prod -c \
  "DELETE FROM audit.bitacora_cambios;"

# Consultar el último evento registrado como audit_pf:
PGPASSWORD="$AUDIT_PF_PASSWORD" psql -h 127.0.0.1 -p 5432 -U audit_pf -d parkflow_prod -x -c \
  "SELECT id, usuario, fecha, tabla, accion FROM audit.bitacora_cambios ORDER BY id DESC LIMIT 3;"
```

3. **Verificar uso de los tablespaces acotados tras la carga de 100k registros**:

```bash
docker exec -it pf-pg-primary df -h /tablespaces/ts_*
```
