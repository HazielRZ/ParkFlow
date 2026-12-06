-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2
-- Archivo: 01_tablespaces.sql
-- Objetivo: Crear los 6 tablespaces acotados (Unidad 3) y las bases de datos
--           parkflow_prod (en ts_prod) y parkflow_analytics (en ts_analytics).
-- Nota DBA: CREATE TABLESPACE y CREATE DATABASE no pueden ejecutarse dentro de
--           un bloque transaccional explícito (BEGIN/COMMIT). Se usa \gexec de
--           psql para ejecución idempotente en modo autocommit.
-- ============================================================================

\set ON_ERROR_STOP on

\echo '=== [01_tablespaces] Creando tablespaces acotados en /tablespaces/* ==='

SELECT 'CREATE TABLESPACE ts_prod LOCATION ''/tablespaces/ts_prod'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_prod')
\gexec

SELECT 'CREATE TABLESPACE ts_analytics LOCATION ''/tablespaces/ts_analytics'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_analytics')
\gexec

SELECT 'CREATE TABLESPACE ts_hist LOCATION ''/tablespaces/ts_hist'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_hist')
\gexec

SELECT 'CREATE TABLESPACE ts_idx LOCATION ''/tablespaces/ts_idx'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_idx')
\gexec

SELECT 'CREATE TABLESPACE ts_cuota_a LOCATION ''/tablespaces/ts_cuota_a'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_cuota_a')
\gexec

SELECT 'CREATE TABLESPACE ts_cuota_b LOCATION ''/tablespaces/ts_cuota_b'''
WHERE NOT EXISTS (SELECT 1 FROM pg_tablespace WHERE spcname = 'ts_cuota_b')
\gexec

\echo '=== [01_tablespaces] Creando bases parkflow_prod y parkflow_analytics ==='

SELECT 'CREATE DATABASE parkflow_prod TABLESPACE ts_prod TEMPLATE template1 ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'parkflow_prod')
\gexec

SELECT 'CREATE DATABASE parkflow_analytics TABLESPACE ts_analytics TEMPLATE template1 ENCODING ''UTF8'''
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'parkflow_analytics')
\gexec

-- Endurecimiento inicial: revocar privilegios implícitos de PUBLIC a nivel base y tablespaces
REVOKE ALL ON DATABASE parkflow_prod FROM PUBLIC;
REVOKE ALL ON DATABASE parkflow_analytics FROM PUBLIC;

REVOKE ALL ON TABLESPACE ts_prod FROM PUBLIC;
REVOKE ALL ON TABLESPACE ts_analytics FROM PUBLIC;
REVOKE ALL ON TABLESPACE ts_hist FROM PUBLIC;
REVOKE ALL ON TABLESPACE ts_idx FROM PUBLIC;
REVOKE ALL ON TABLESPACE ts_cuota_a FROM PUBLIC;
REVOKE ALL ON TABLESPACE ts_cuota_b FROM PUBLIC;

\echo '=== [01_tablespaces] Resumen de tablespaces y bases creadas ==='
SELECT spcname AS tablespace, pg_tablespace_location(oid) AS ruta_montaje
FROM pg_tablespace
WHERE spcname LIKE 'ts_%'
ORDER BY spcname;

SELECT d.datname AS base_datos, t.spcname AS tablespace_base
FROM pg_database d
JOIN pg_tablespace t ON t.oid = d.dattablespace
WHERE d.datname IN ('parkflow_prod', 'parkflow_analytics')
ORDER BY d.datname;
