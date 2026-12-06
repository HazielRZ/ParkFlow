# ParkFlow ABD Docker Lab — Fases 1, 2 y 3

Entorno reproducible de **Administración de Bases de Datos (ABD)** en `/dba-lab`, manteniendo intacto `/client-app` y habilitando conexión opcional en `/api-backend` vía `DATABASE_URL`.

## Topología de Red (`parkflow_net`: `172.28.0.0/24`)

| Servicio | Contenedor | IP Estática | Rol |
| :--- | :--- | :--- | :--- |
| `pg-primary` | `pf-pg-primary` | `172.28.0.10` | Primario PostgreSQL 16 + `pgaudit` + 6 tablespaces acotados |
| `pg-mirror` | `pf-pg-mirror` | `172.28.0.11` | Standby síncrono (`FIRST 1 (pg_mirror)`) |
| `pg-replica` | `pf-pg-replica` | `172.28.0.12` | Standby asíncrono candidato a failover |
| `pg-recovery` | `pf-pg-recovery` | `172.28.0.13` | Perfil `recovery`: nodo aislado para PITR (Unidad 5) |
| `pg-migrate` | `pf-pg-migrate` | `172.28.0.14` | Perfil `migration`: PostgreSQL 17 destino (Unidad 5) |
| `haproxy` | `pf-haproxy` | `172.28.0.20` | Balanceador TCP (`:5432` -> primario activo, `:8404/stats`) |

---

## Fase 1: Infraestructura y Volúmenes Acotados

```bash
cd dba-lab
cp .env.example .env
# Edita .env y sustituye todos los valores CHANGE_ME_*

chmod +x scripts/00_setup_loop_disks.sh
sudo ./scripts/00_setup_loop_disks.sh
docker compose up -d --build
```

---

## Fase 2: Esquema SQL, Roles, Auditoría Inmutable y Carga 100k

```bash
cd dba-lab
chmod +x scripts/01_apply_phase2_sql.sh
./scripts/01_apply_phase2_sql.sh
```

---

## Fase 3: Conexión de `/api-backend`, `/client-app` y Simulador de Tráfico RTO/RPO

### 1. Levantar `/api-backend` conectado a HAProxy (`localhost:5432`) como `app_pf`

En una terminal de Linux/WSL2:

```bash
set -a && source dba-lab/.env && set +a
cd api-backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export DATABASE_URL="postgresql://app_pf:${APP_PF_PASSWORD}@127.0.0.1:5432/parkflow_prod"
uvicorn src.main:app --host 0.0.0.0 --port 8000
```

### 2. Verificar endpoints contra `parkflow_prod`

En otra terminal:

```bash
# 1. Salud del clúster (inet_server_addr = 172.28.0.10, pg_is_in_recovery = false, libres por zona)
curl -s http://127.0.0.1:8000/api/health/db | python3 -m json.tool

# 2. Lectura de zonas/cajones y snapshot de aforo consumido por /client-app
curl -s http://127.0.0.1:8000/api/zonas | python3 -m json.tool | head -n 35
curl -s http://127.0.0.1:8000/api/aforo | python3 -m json.tool | head -n 35

# 3. Escritura directa sobre parkflow_prod (actualiza cajones, dispara trigger audit e inserta en historial_ocupacion)
curl -s -X POST http://127.0.0.1:8000/api/cajones/1/estado \
  -H "Content-Type: application/json" \
  -d '{"estado": "Ocupado", "confianza": 0.96, "iou_ratio": 0.84, "tipo_vehiculo": "car"}' | python3 -m json.tool
```

### 3. Levantar `/client-app` (sin modificar su código)

```bash
cd client-app
npm install
npm run dev
```

Al abrir `http://localhost:5173`, la PWA se conecta a `ws://localhost:8000/ws/parking-states`, recibe los 240 cajones iniciales desde `parkflow_prod` y refleja en tiempo real cada actualización.

### 4. Ejecutar el simulador de tráfico continuo (`simulate_traffic.py`)

Genera actualizaciones cada 3 segundos y guarda el registro CSV de IDs confirmados (`historial_id`) y ventanas `RTO` en `/dba-lab/evidencias/`:

```bash
cd dba-lab
chmod +x scripts/simulate_traffic.py
python3 scripts/simulate_traffic.py --interval 3
```

Para hacer una corrida rápida de prueba de 5 eventos:

```bash
python3 scripts/simulate_traffic.py --interval 1 --max-events 5
```

---

## Fase 3: Conexión con `/api-backend` (FastAPI), `/client-app` y Simulador RTO/RPO

### 1. Levantar `/api-backend` conectado a HAProxy (`:5432`) usando el rol `app_pf`

En una terminal dentro de Linux/WSL2:

```bash
# Cargar APP_PF_PASSWORD desde /dba-lab/.env sin hardcodearla
set -a && source dba-lab/.env && set +a

cd api-backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

export DATABASE_URL="postgresql://app_pf:${APP_PF_PASSWORD}@127.0.0.1:5432/parkflow_prod"
uvicorn src.main:app --host 0.0.0.0 --port 8000
```

### 2. Verificar endpoints de salud y lectura/escritura sobre `parkflow_prod`

En otra terminal:

```bash
# Nodo PostgreSQL conectado (inet_server_addr = 172.28.0.10, pg_is_in_recovery = false) y libres por zona
curl -s http://127.0.0.1:8000/api/health/db | python3 -m json.tool

# Lectura directa de las 4 zonas y 240 cajones
curl -s http://127.0.0.1:8000/api/zonas | head -c 600 && echo ""

# Snapshot público compatible con paneles LED / PWA
curl -s http://127.0.0.1:8000/api/aforo | head -c 600 && echo ""

# Actualizar estado de un cajón como app_pf (dispara trigger de auditoría e inserta en historial_ocupacion)
curl -s -X POST http://127.0.0.1:8000/api/cajones/1/estado \
  -H "Content-Type: application/json" \
  -d '{"estado": "Ocupado", "confianza": 0.96, "iou_ratio": 0.84, "tipo_vehiculo": "car"}' | python3 -m json.tool
```

### 3. Conectar `/client-app` en vivo (sin modificar su código)

En una tercera terminal:

```bash
cd client-app
npm install
npm run dev -- --host 0.0.0.0
```

Al abrir `http://localhost:5173`, el hook WebSocket (`ws://localhost:8000/ws/parking-states`) recibe automáticamente los 240 cajones desde `parkflow_prod` y refleja en vivo cada cambio emitido por `simulate_traffic.py`.

### 4. Ejecutar el simulador de tráfico continuo (medición de RTO y RPO en CSV)

```bash
cd dba-lab
chmod +x scripts/simulate_traffic.py
python3 scripts/simulate_traffic.py --interval 3
```

El script guarda automáticamente cada escritura confirmada (`historial_id`, `db_node`, `latency_ms`, `rto_window_s`) en `dba-lab/evidencias/traffic_rto_rpo_<fecha>.csv`.

---

## Fase 4: Monitoreo con Prometheus y Grafana (Unidad 6)

### 1. Inicializar carpeta de métricas y levantar la pila completa

```bash
cd ~/ParkFlow/dba-lab
sudo ./scripts/00_setup_loop_disks.sh
docker compose up -d
docker compose ps
```

Servicios nuevos añadidos:
- `pf-postgres-exporter-primary` (`172.28.0.30:9187`) y `pf-postgres-exporter-replica` (`172.28.0.31:9187`)
- `pf-node-exporter` (`172.28.0.32:9100`, con textfile collector en `./backups/metrics` y montajes `./storage`)
- `pf-prometheus` (`172.28.0.33`, puerto `9090` — scrape cada `10s` y 5 reglas en `alert_rules.yml`)
- `pf-grafana` (`172.28.0.34`, puerto `3000` — datasource `Prometheus-ParkFlow` y dashboard `ParkFlow ABD — Observabilidad PostgreSQL 16 (Unidad 6)` aprovisionados automáticamente)

Accesos web (usando la IP de tu VM):
- Prometheus Targets: `http://<IP_VM>:9090/targets` y Alerts: `http://<IP_VM>:9090/alerts`
- Grafana: `http://<IP_VM>:3000` (usuario/contraseña definidos en `dba-lab/.env`)

---

## Fase 5: Scripts de Pruebas Automatizadas y Evidencias (Unidades 3 a 6)

Otorga permisos de ejecución y corre unidad por unidad (cada script guarda automáticamente su bitácora con marcas de tiempo ISO-8601 en `dba-lab/evidencias/`):

```bash
cd ~/ParkFlow/dba-lab
chmod +x scripts/test_u3_storage_roles.sh \
         scripts/test_u4_logs_recovery_idx.sh \
         scripts/test_u5_ha_backup_pitr_mig.sh \
         scripts/test_u6_monitoring_audit.sh

# Unidad 3: Tablespaces acotados, agotamiento de cuota 30M/60M y mínimo privilegio
./scripts/test_u3_storage_roles.sh

# Unidad 4: WAL, crash recovery (SIGKILL) y optimización con EXPLAIN/VACUUM/REINDEX
./scripts/test_u4_logs_recovery_idx.sh

# Unidad 5: HA (a=mirror sync, b=failover+pg_rewind, c=backups, d=PITR, e=migración PG17)
./scripts/test_u5_ha_backup_pitr_mig.sh all

# Unidad 6: Prometheus, Grafana, prueba de alerta (>24h) y auditoría (triggers + pgaudit)
./scripts/test_u6_monitoring_audit.sh
```

También puedes ejecutar sub-pruebas individuales de Unidad 5 pasando `a`, `b`, `c`, `d` o `e`:

```bash
./scripts/test_u5_ha_backup_pitr_mig.sh c
./scripts/test_u5_ha_backup_pitr_mig.sh d
```
