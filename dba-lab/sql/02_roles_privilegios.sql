-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2
-- Archivo: 02_roles_privilegios.sql
-- Objetivo: Crear los 6 roles con principio de mínimo privilegio leyendo las
--           contraseñas exclusivamente vía variables de psql (-v):
--             -v dba_pf_password=...
--             -v app_pf_password=...
--             -v viewer_pf_password=...
--             -v audit_pf_password=...
--             -v repl_pf_password=...
--             -v backup_pf_password=...
-- ============================================================================

\set ON_ERROR_STOP on

-- Verificar que todas las variables de contraseña hayan sido suministradas con -v
\if :{?dba_pf_password}
\else
    \warn 'ERROR: Falta variable -v dba_pf_password'
    \quit
\endif
\if :{?app_pf_password}
\else
    \warn 'ERROR: Falta variable -v app_pf_password'
    \quit
\endif
\if :{?viewer_pf_password}
\else
    \warn 'ERROR: Falta variable -v viewer_pf_password'
    \quit
\endif
\if :{?audit_pf_password}
\else
    \warn 'ERROR: Falta variable -v audit_pf_password'
    \quit
\endif
\if :{?repl_pf_password}
\else
    \warn 'ERROR: Falta variable -v repl_pf_password'
    \quit
\endif
\if :{?backup_pf_password}
\else
    \warn 'ERROR: Falta variable -v backup_pf_password'
    \quit
\endif

\echo '=== [02_roles_privilegios] Creando/actualizando los 6 roles de ParkFlow ==='

-- 1. dba_pf: Administrador de esquemas y objetos de ParkFlow (sin SUPERUSER)
SELECT format(
    'CREATE ROLE dba_pf WITH LOGIN NOSUPERUSER CREATEDB CREATEROLE NOREPLICATION CONNECTION LIMIT 15 PASSWORD %L',
    :'dba_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'dba_pf')
\gexec

SELECT format(
    'ALTER ROLE dba_pf WITH LOGIN NOSUPERUSER CREATEDB CREATEROLE NOREPLICATION CONNECTION LIMIT 15 PASSWORD %L',
    :'dba_pf_password'
)
\gexec

-- 2. app_pf: Rol operativo del backend FastAPI (lectura/escritura acotada en parkflow_prod)
SELECT format(
    'CREATE ROLE app_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 40 PASSWORD %L',
    :'app_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_pf')
\gexec

SELECT format(
    'ALTER ROLE app_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 40 PASSWORD %L',
    :'app_pf_password'
)
\gexec

-- 3. viewer_pf: Rol de consulta analítica y tableros (solo SELECT en tablas no sensibles)
SELECT format(
    'CREATE ROLE viewer_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 20 PASSWORD %L',
    :'viewer_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'viewer_pf')
\gexec

SELECT format(
    'ALTER ROLE viewer_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 20 PASSWORD %L',
    :'viewer_pf_password'
)
\gexec

-- 4. audit_pf: Propietario exclusivo del esquema audit y bitácora inmutable
SELECT format(
    'CREATE ROLE audit_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 10 PASSWORD %L',
    :'audit_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'audit_pf')
\gexec

SELECT format(
    'ALTER ROLE audit_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION CONNECTION LIMIT 10 PASSWORD %L',
    :'audit_pf_password'
)
\gexec

-- 5. repl_pf: Rol exclusivo para replicación por streaming físico (sin acceso SQL a bases de negocio)
SELECT format(
    'CREATE ROLE repl_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE REPLICATION CONNECTION LIMIT 10 PASSWORD %L',
    :'repl_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'repl_pf')
\gexec

SELECT format(
    'ALTER ROLE repl_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE REPLICATION CONNECTION LIMIT 10 PASSWORD %L',
    :'repl_pf_password'
)
\gexec

-- 6. backup_pf: Rol exclusivo para pg_dump y pg_basebackup (solo lectura global + checkpoint + replication)
SELECT format(
    'CREATE ROLE backup_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE REPLICATION CONNECTION LIMIT 5 PASSWORD %L',
    :'backup_pf_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'backup_pf')
\gexec

SELECT format(
    'ALTER ROLE backup_pf WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE REPLICATION CONNECTION LIMIT 5 PASSWORD %L',
    :'backup_pf_password'
)
\gexec

GRANT pg_read_all_data, pg_checkpoint TO backup_pf;

\echo '=== [02_roles_privilegios] Asignando permisos sobre bases y tablespaces ==='

-- Permisos de conexión por base según mínimo privilegio
GRANT CONNECT, TEMPORARY, CREATE ON DATABASE parkflow_prod TO dba_pf;
GRANT CONNECT ON DATABASE parkflow_prod TO app_pf, viewer_pf, audit_pf, backup_pf;
REVOKE CONNECT ON DATABASE parkflow_prod FROM repl_pf, PUBLIC;

GRANT CONNECT, TEMPORARY, CREATE ON DATABASE parkflow_analytics TO dba_pf;
GRANT CONNECT ON DATABASE parkflow_analytics TO viewer_pf, backup_pf;
REVOKE CONNECT ON DATABASE parkflow_analytics FROM app_pf, audit_pf, repl_pf, PUBLIC;

-- Permisos sobre tablespaces:
-- dba_pf administra los tablespaces productivos/analíticos;
-- ts_cuota_a (30M) y ts_cuota_b (60M) se asignan de forma diferenciada para pruebas U3 de cuotas.
GRANT CREATE ON TABLESPACE ts_prod, ts_analytics, ts_hist, ts_idx, ts_cuota_a, ts_cuota_b TO dba_pf;
GRANT CREATE ON TABLESPACE ts_prod, ts_idx TO audit_pf;
GRANT CREATE ON TABLESPACE ts_cuota_a TO app_pf;

-- Endurecer esquema public en parkflow_prod
\connect parkflow_prod
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO dba_pf;
GRANT USAGE ON SCHEMA public TO app_pf, viewer_pf, backup_pf;

-- Endurecer esquema public en parkflow_analytics
\connect parkflow_analytics
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO dba_pf;
GRANT USAGE ON SCHEMA public TO viewer_pf, backup_pf;

\connect postgres
\echo '=== [02_roles_privilegios] Matriz de atributos de los 6 roles ==='
SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolconnlimit
FROM pg_roles
WHERE rolname IN ('dba_pf', 'app_pf', 'viewer_pf', 'audit_pf', 'repl_pf', 'backup_pf')
ORDER BY rolname;
