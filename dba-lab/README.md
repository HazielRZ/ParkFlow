# ParkFlow ABD Docker Lab — Fase 1: Infraestructura y Volúmenes Acotados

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

Para que `mount -o loop` de archivos `.img` ext4 sea visible dentro de los contenedores con cuotas exactas de `30M` / `60M` / `150M` / `200M` / `250M`:

1. Ejecuta el laboratorio dentro del **sistema de archivos Linux nativo** de WSL2 (por ejemplo `~/ParkFlow/dba-lab`) o en una VM Linux, **no** sobre rutas `/mnt/c/...` (NTFS de Windows no respeta permisos POSIX `0700` ni UID `999` de PostgreSQL de forma nativa).
2. Si utilizas Docker Desktop en Windows con backend WSL2, recuerda que cada distribución WSL2 tiene su propio namespace de montajes; si el montaje `loop` se hizo desde otra distro distinta a `docker-desktop`, considera correr `dockerd` nativo dentro de Ubuntu WSL2 o validar `df -h /tablespaces/ts_cuota_a` dentro de `pf-pg-primary` para confirmar que refleja `30M`.
3. Tras reiniciar WSL2 o Linux, los montajes `loop` se pierden en memoria; vuelve a ejecutar `sudo ./scripts/00_setup_loop_disks.sh` **antes** de `docker compose up -d` (el script reutiliza los archivos `.img` existentes sin reformatearlos).

## Pasos de Ejecución y Validación (Fase 1)

### 1. Configurar credenciales locales (fuera de Git)

```bash
cd dba-lab
cp .env.example .env
# Edita .env y sustituye todos los valores CHANGE_ME_* por contraseñas reales
```

### 2. Crear y montar los 6 volúmenes acotados ext4

```bash
chmod +x scripts/00_setup_loop_disks.sh
sudo ./scripts/00_setup_loop_disks.sh
```

Verifica que los 6 puntos de montaje aparezcan con su tamaño exacto (`200M`, `150M`, `250M`, `150M`, `30M`, `60M`):

```bash
sudo ./scripts/00_setup_loop_disks.sh --status
```

### 3. Construir la imagen custom y levantar el clúster base

```bash
docker compose up -d --build
docker compose ps
```

### 4. Comandos de Validación de Fase 1

1. **Verificar discos acotados dentro de `pg-primary`** (deben coincidir con 200M, 150M, 250M, 150M, 30M, 60M y dueño `postgres`):

```bash
docker exec -it pf-pg-primary df -h /tablespaces/ts_*
docker exec -it pf-pg-primary ls -ld /tablespaces/ts_*
```

2. **Verificar `pgaudit` y `pg_stat_statements` precargados**:

```bash
docker exec -it pf-pg-primary psql -U postgres -d postgres -c "SHOW shared_preload_libraries;"
docker exec -it pf-pg-primary psql -U postgres -d postgres -c "\dx"
```

3. **Verificar replicación síncrona (`pg_mirror`) y asíncrona (`pg_replica`)**:

```bash
docker exec -it pf-pg-primary psql -U postgres -d postgres -x -c \
  "SELECT application_name, client_addr, state, sync_state FROM pg_stat_replication;"
```

Resultado esperado:
- `pg_mirror` (`172.28.0.11`): `state = streaming`, `sync_state = sync`
- `pg_replica` (`172.28.0.12`): `state = streaming`, `sync_state = async`

4. **Verificar enrutamiento a través de HAProxy (`localhost:5432`) y panel de stats (`http://localhost:8404/stats`)**:

```bash
psql "host=127.0.0.1 port=5432 user=postgres dbname=postgres" -c \
  "SELECT inet_server_addr(), pg_is_in_recovery();"
```

Resultado esperado: `inet_server_addr = 172.28.0.10`, `pg_is_in_recovery = f`.
