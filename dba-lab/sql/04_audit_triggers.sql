-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2
-- Archivo: 04_audit_triggers.sql
-- Objetivo:
--   1) Crear el esquema audit propiedad exclusiva de audit_pf.
--   2) Crear la tabla inmutable audit.bitacora_cambios (usuario, fecha, tabla,
--      accion, valor_anterior JSONB, valor_nuevo JSONB).
--   3) Crear funciones y triggers SECURITY DEFINER sobre usuarios, zonas y cajones.
--   4) Revocar UPDATE, DELETE y TRUNCATE a app_pf, PUBLIC y demás roles operativos,
--      más trigger preventivo de inmutabilidad append-only.
-- ============================================================================

\set ON_ERROR_STOP on

\connect parkflow_prod
\echo '=== [04_audit_triggers] Configurando esquema audit y bitácora inmutable ==='

BEGIN;

CREATE SCHEMA IF NOT EXISTS audit AUTHORIZATION audit_pf;

-- Aislar el esquema audit frente a PUBLIC, app_pf y viewer_pf
REVOKE ALL ON SCHEMA audit FROM PUBLIC;
REVOKE ALL ON SCHEMA audit FROM app_pf, viewer_pf;
GRANT USAGE ON SCHEMA audit TO audit_pf, dba_pf;

-- Crear objetos de auditoría bajo la titularidad exclusiva de audit_pf
SET LOCAL ROLE audit_pf;

CREATE TABLE IF NOT EXISTS audit.bitacora_cambios (
    id              BIGSERIAL,
    usuario         VARCHAR(128) NOT NULL DEFAULT session_user,
    fecha           TIMESTAMPTZ  NOT NULL DEFAULT clock_timestamp(),
    tabla           VARCHAR(64)  NOT NULL,
    accion          VARCHAR(16)  NOT NULL,
    valor_anterior  JSONB,
    valor_nuevo     JSONB,
    CONSTRAINT pk_audit_bitacora_cambios PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_audit_accion CHECK (accion IN ('INSERT', 'UPDATE', 'DELETE'))
) TABLESPACE ts_prod;

CREATE INDEX IF NOT EXISTS idx_audit_bitacora_fecha_tabla
    ON audit.bitacora_cambios (fecha DESC, tabla)
    TABLESPACE ts_idx;

-- Función trigger SECURITY DEFINER propiedad de audit_pf con search_path fijo seguro
CREATE OR REPLACE FUNCTION audit.fn_registrar_cambio()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = audit, pg_catalog
AS $$
DECLARE
    v_actor VARCHAR(128);
BEGIN
    -- session_user preserva el rol autenticado real (ej. app_pf / dba_pf) aunque
    -- current_user dentro de SECURITY DEFINER sea audit_pf.
    v_actor := COALESCE(
        NULLIF(pg_catalog.current_setting('parkflow.actor', true), ''),
        SESSION_USER
    );

    IF TG_OP = 'INSERT' THEN
        INSERT INTO audit.bitacora_cambios (
            usuario, fecha, tabla, accion, valor_anterior, valor_nuevo
        ) VALUES (
            v_actor, pg_catalog.clock_timestamp(), TG_TABLE_NAME, 'INSERT', NULL, to_jsonb(NEW)
        );
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO audit.bitacora_cambios (
            usuario, fecha, tabla, accion, valor_anterior, valor_nuevo
        ) VALUES (
            v_actor, pg_catalog.clock_timestamp(), TG_TABLE_NAME, 'UPDATE', to_jsonb(OLD), to_jsonb(NEW)
        );
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        INSERT INTO audit.bitacora_cambios (
            usuario, fecha, tabla, accion, valor_anterior, valor_nuevo
        ) VALUES (
            v_actor, pg_catalog.clock_timestamp(), TG_TABLE_NAME, 'DELETE', to_jsonb(OLD), NULL
        );
        RETURN OLD;
    END IF;

    RETURN NULL;
END;
$$;

-- Defensa en profundidad: bloquear cualquier intento de UPDATE, DELETE o TRUNCATE
CREATE OR REPLACE FUNCTION audit.fn_bloquear_mutacion_bitacora()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = audit, pg_catalog
AS $$
BEGIN
    RAISE EXCEPTION 'Operación % prohibida: audit.bitacora_cambios es inmutable', TG_OP
        USING ERRCODE = '42501';
END;
$$;

DROP TRIGGER IF EXISTS trg_bitacora_inmutable_row ON audit.bitacora_cambios;
CREATE TRIGGER trg_bitacora_inmutable_row
    BEFORE UPDATE OR DELETE ON audit.bitacora_cambios
    FOR EACH ROW
    EXECUTE FUNCTION audit.fn_bloquear_mutacion_bitacora();

DROP TRIGGER IF EXISTS trg_bitacora_inmutable_truncate ON audit.bitacora_cambios;
CREATE TRIGGER trg_bitacora_inmutable_truncate
    BEFORE TRUNCATE ON audit.bitacora_cambios
    FOR EACH STATEMENT
    EXECUTE FUNCTION audit.fn_bloquear_mutacion_bitacora();

RESET ROLE;

-- Revocar privilegios de mutación en la bitácora a app_pf, PUBLIC y demás roles
REVOKE ALL ON TABLE audit.bitacora_cambios FROM PUBLIC, app_pf, viewer_pf;
REVOKE ALL ON SEQUENCE audit.bitacora_cambios_id_seq FROM PUBLIC, app_pf, viewer_pf;
GRANT SELECT ON TABLE audit.bitacora_cambios TO audit_pf, dba_pf;
REVOKE UPDATE, DELETE, TRUNCATE ON TABLE audit.bitacora_cambios FROM PUBLIC, app_pf, viewer_pf, dba_pf, backup_pf;

REVOKE ALL ON FUNCTION audit.fn_registrar_cambio() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION audit.fn_registrar_cambio() TO audit_pf, dba_pf, app_pf;

-- Asociar triggers de auditoría sobre usuarios, zonas y cajones
DROP TRIGGER IF EXISTS trg_audit_usuarios ON public.usuarios;
CREATE TRIGGER trg_audit_usuarios
    AFTER INSERT OR UPDATE OR DELETE ON public.usuarios
    FOR EACH ROW
    EXECUTE FUNCTION audit.fn_registrar_cambio();

DROP TRIGGER IF EXISTS trg_audit_zonas ON public.zonas;
CREATE TRIGGER trg_audit_zonas
    AFTER INSERT OR UPDATE OR DELETE ON public.zonas
    FOR EACH ROW
    EXECUTE FUNCTION audit.fn_registrar_cambio();

DROP TRIGGER IF EXISTS trg_audit_cajones ON public.cajones;
CREATE TRIGGER trg_audit_cajones
    AFTER INSERT OR UPDATE OR DELETE ON public.cajones
    FOR EACH ROW
    EXECUTE FUNCTION audit.fn_registrar_cambio();

COMMIT;

\echo '=== [04_audit_triggers] Verificación de triggers y propietario de audit ==='
SELECT nspname AS esquema, pg_get_userbyid(nspowner) AS propietario
FROM pg_namespace
WHERE nspname = 'audit';

SELECT event_object_table AS tabla_auditada, trigger_name, string_agg(event_manipulation, ', ' ORDER BY event_manipulation) AS eventos
FROM information_schema.triggers
WHERE trigger_schema = 'public'
GROUP BY event_object_table, trigger_name
ORDER BY event_object_table;
