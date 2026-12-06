-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2
-- Archivo: 03_schema_parkflow.sql
-- Objetivo:
--   1) Crear en parkflow_prod las tablas operativas e históricas distribuidas
--      en ts_prod, ts_hist y ts_idx:
--        - zonas
--        - cajones
--        - usuarios (con CHECK (correo LIKE '%@morelia.tecnm.mx'))
--        - sesiones_acceso
--        - alertas_saturacion
--        - historial_ocupacion
--   2) Crear en parkflow_analytics la tabla analítica metricas_horarias (ts_analytics).
--   3) Aplicar permisos granulares por tabla/columna para dba_pf, app_pf y viewer_pf.
-- ============================================================================

\set ON_ERROR_STOP on

\echo '=== [03_schema_parkflow] Creando esquema relacional en parkflow_prod ==='
\connect parkflow_prod

BEGIN;

-- 1. Catálogo de zonas de estacionamiento (Campus 1 y Campus 2)
CREATE TABLE IF NOT EXISTS public.zonas (
    id                  SERIAL,
    codigo              VARCHAR(32)  NOT NULL,
    parking_lot_id      VARCHAR(64)  NOT NULL,
    nombre              VARCHAR(120) NOT NULL,
    campus              VARCHAR(30)  NOT NULL,
    capacidad_total     INTEGER      NOT NULL,
    staff_only          BOOLEAN      NOT NULL DEFAULT FALSE,
    umbral_saturacion   NUMERIC(4,2) NOT NULL DEFAULT 0.90,
    camera_id           UUID,
    activa              BOOLEAN      NOT NULL DEFAULT TRUE,
    actualizado_en      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_zonas PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_zonas_codigo UNIQUE (codigo) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_zonas_parking_lot_id UNIQUE (parking_lot_id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_zonas_campus CHECK (campus IN ('Campus 1', 'Campus 2')),
    CONSTRAINT ck_zonas_capacidad CHECK (capacidad_total > 0),
    CONSTRAINT ck_zonas_umbral CHECK (umbral_saturacion > 0.00 AND umbral_saturacion <= 1.00)
) TABLESPACE ts_prod;

-- 2. Cajones físicos monitoreados por visión computacional (INT-SW-01)
CREATE TABLE IF NOT EXISTS public.cajones (
    id                      SERIAL,
    zona_id                 INTEGER      NOT NULL,
    codigo_cajon            VARCHAR(20)  NOT NULL,
    polygon_id              VARCHAR(64)  NOT NULL,
    estado                  VARCHAR(15)  NOT NULL DEFAULT 'Libre',
    tipo_cajon              VARCHAR(20)  NOT NULL DEFAULT 'general',
    tipo_vehiculo           VARCHAR(15),
    confianza               NUMERIC(4,3) NOT NULL DEFAULT 1.000,
    iou_ratio               NUMERIC(4,3) NOT NULL DEFAULT 0.000,
    coordenadas_poligono    JSONB        NOT NULL DEFAULT '[[0,0],[1,0],[1,1],[0,1]]'::jsonb,
    activo                  BOOLEAN      NOT NULL DEFAULT TRUE,
    ultimo_cambio           TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_cajones PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT fk_cajones_zona FOREIGN KEY (zona_id)
        REFERENCES public.zonas (id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT uq_cajones_polygon_id UNIQUE (polygon_id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_cajones_zona_codigo UNIQUE (zona_id, codigo_cajon) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_cajones_estado CHECK (estado IN ('Libre', 'Ocupado', 'En maniobra')),
    CONSTRAINT ck_cajones_tipo CHECK (tipo_cajon IN ('general', 'staff', 'accesible', 'motocicleta')),
    CONSTRAINT ck_cajones_vehiculo CHECK (
        tipo_vehiculo IS NULL OR tipo_vehiculo IN ('car', 'truck', 'motorcycle', 'bus')
    ),
    CONSTRAINT ck_cajones_confianza CHECK (confianza >= 0.000 AND confianza <= 1.000),
    CONSTRAINT ck_cajones_iou CHECK (iou_ratio >= 0.000 AND iou_ratio <= 1.000),
    CONSTRAINT ck_cajones_poligono_json CHECK (
        jsonb_typeof(coordenadas_poligono) = 'array'
        AND jsonb_array_length(coordenadas_poligono) >= 3
    )
) TABLESPACE ts_prod;

CREATE INDEX IF NOT EXISTS idx_cajones_zona_estado
    ON public.cajones (zona_id, estado)
    TABLESPACE ts_idx;

-- 3. Usuarios institucionales del TecNM Campus Morelia
CREATE TABLE IF NOT EXISTS public.usuarios (
    id                      SERIAL,
    correo                  VARCHAR(255) NOT NULL,
    nombre_completo         VARCHAR(150) NOT NULL,
    password_hash           VARCHAR(255) NOT NULL,
    rol                     VARCHAR(30)  NOT NULL,
    numero_control_empleado VARCHAR(30),
    activo                  BOOLEAN      NOT NULL DEFAULT TRUE,
    creado_en               TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_usuarios PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_usuarios_correo UNIQUE (correo) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_usuarios_control UNIQUE (numero_control_empleado) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_usuarios_correo_tecnm CHECK (correo LIKE '%@morelia.tecnm.mx'),
    CONSTRAINT ck_usuarios_correo_localpart CHECK (position('@' IN correo) > 1),
    CONSTRAINT ck_usuarios_rol CHECK (
        rol IN ('Administrador', 'Vigilancia', 'Docente', 'Administrativo', 'Estudiante')
    )
) TABLESPACE ts_prod;

-- 4. Sesiones de autenticación y control de acceso
CREATE TABLE IF NOT EXISTS public.sesiones_acceso (
    id              BIGSERIAL,
    usuario_id      INTEGER      NOT NULL,
    zona_id         INTEGER,
    token_jti       UUID         NOT NULL,
    ip_origen       INET         NOT NULL,
    agente_usuario  VARCHAR(255),
    inicio_en       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    expira_en       TIMESTAMPTZ  NOT NULL,
    cerrada_en      TIMESTAMPTZ,
    activa          BOOLEAN      NOT NULL DEFAULT TRUE,
    CONSTRAINT pk_sesiones_acceso PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT fk_sesiones_usuario FOREIGN KEY (usuario_id)
        REFERENCES public.usuarios (id) ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_sesiones_zona FOREIGN KEY (zona_id)
        REFERENCES public.zonas (id) ON DELETE SET NULL ON UPDATE CASCADE,
    CONSTRAINT uq_sesiones_token_jti UNIQUE (token_jti) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_sesiones_vigencia CHECK (expira_en > inicio_en)
) TABLESPACE ts_prod;

CREATE INDEX IF NOT EXISTS idx_sesiones_usuario_activa
    ON public.sesiones_acceso (usuario_id, activa)
    TABLESPACE ts_idx;

-- 5. Alertas operativas por saturación de zonas (>= 90%)
CREATE TABLE IF NOT EXISTS public.alertas_saturacion (
    id                      BIGSERIAL,
    zona_id                 INTEGER      NOT NULL,
    porcentaje_ocupacion    NUMERIC(5,2) NOT NULL,
    cajones_ocupados        INTEGER      NOT NULL,
    capacidad_zona          INTEGER      NOT NULL,
    nivel                   VARCHAR(15)  NOT NULL,
    estado_alerta           VARCHAR(15)  NOT NULL DEFAULT 'activa',
    generada_en             TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    resuelta_en             TIMESTAMPTZ,
    CONSTRAINT pk_alertas_saturacion PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT fk_alertas_zona FOREIGN KEY (zona_id)
        REFERENCES public.zonas (id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT ck_alertas_pct CHECK (porcentaje_ocupacion >= 0.00 AND porcentaje_ocupacion <= 100.00),
    CONSTRAINT ck_alertas_ocupados CHECK (cajones_ocupados >= 0 AND capacidad_zona > 0 AND cajones_ocupados <= capacidad_zona),
    CONSTRAINT ck_alertas_nivel CHECK (nivel IN ('preventiva', 'critica', 'saturada')),
    CONSTRAINT ck_alertas_estado CHECK (estado_alerta IN ('activa', 'atendida', 'resuelta')),
    CONSTRAINT ck_alertas_resolucion CHECK (resuelta_en IS NULL OR resuelta_en >= generada_en)
) TABLESPACE ts_prod;

CREATE INDEX IF NOT EXISTS idx_alertas_zona_estado
    ON public.alertas_saturacion (zona_id, estado_alerta, generada_en DESC)
    TABLESPACE ts_idx;

-- 6. Serie histórica de eventos de ocupación (alojada en tablespace dedicado ts_hist)
-- Nota: El índice compuesto de optimización analítica se crea en 06_indices_mantenimiento.sql
--       después de medir la línea base con EXPLAIN (ANALYZE, BUFFERS).
CREATE TABLE IF NOT EXISTS public.historial_ocupacion (
    id                  BIGSERIAL,
    cajon_id            INTEGER      NOT NULL,
    zona_id             INTEGER      NOT NULL,
    estado              VARCHAR(15)  NOT NULL,
    franja_horaria      VARCHAR(15)  NOT NULL,
    porcentaje_zona     NUMERIC(5,2) NOT NULL,
    confianza           NUMERIC(4,3) NOT NULL,
    iou_ratio           NUMERIC(4,3) NOT NULL,
    tipo_vehiculo       VARCHAR(15),
    fuente              VARCHAR(10)  NOT NULL DEFAULT 'cv',
    registrado_en       TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_historial_ocupacion PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT fk_historial_cajon FOREIGN KEY (cajon_id)
        REFERENCES public.cajones (id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT fk_historial_zona FOREIGN KEY (zona_id)
        REFERENCES public.zonas (id) ON DELETE RESTRICT ON UPDATE CASCADE,
    CONSTRAINT ck_historial_estado CHECK (estado IN ('Libre', 'Ocupado', 'En maniobra')),
    CONSTRAINT ck_historial_franja CHECK (franja_horaria IN ('Matutino', 'Vespertino', 'Nocturno')),
    CONSTRAINT ck_historial_pct_zona CHECK (porcentaje_zona >= 0.00 AND porcentaje_zona <= 100.00),
    CONSTRAINT ck_historial_confianza CHECK (confianza >= 0.000 AND confianza <= 1.000),
    CONSTRAINT ck_historial_iou CHECK (iou_ratio >= 0.000 AND iou_ratio <= 1.000),
    CONSTRAINT ck_historial_vehiculo CHECK (
        tipo_vehiculo IS NULL OR tipo_vehiculo IN ('car', 'truck', 'motorcycle', 'bus')
    ),
    CONSTRAINT ck_historial_fuente CHECK (fuente IN ('cv', 'manual', 'simulador'))
) TABLESPACE ts_hist;

-- Transferir propiedad administrativa del modelo productivo a dba_pf
ALTER TABLE public.zonas OWNER TO dba_pf;
ALTER TABLE public.cajones OWNER TO dba_pf;
ALTER TABLE public.usuarios OWNER TO dba_pf;
ALTER TABLE public.sesiones_acceso OWNER TO dba_pf;
ALTER TABLE public.alertas_saturacion OWNER TO dba_pf;
ALTER TABLE public.historial_ocupacion OWNER TO dba_pf;

-- Privilegios de mínimo privilegio en parkflow_prod
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

-- app_pf: lectura/escritura operativa sin DELETE masivo ni TRUNCATE
GRANT SELECT, INSERT, UPDATE ON TABLE
    public.zonas,
    public.cajones,
    public.usuarios,
    public.sesiones_acceso,
    public.alertas_saturacion
TO app_pf;

GRANT SELECT, INSERT ON TABLE public.historial_ocupacion TO app_pf;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_pf;

-- viewer_pf: solo lectura en tablas operativas y columnas no sensibles de usuarios (sin password_hash)
GRANT SELECT ON TABLE
    public.zonas,
    public.cajones,
    public.alertas_saturacion,
    public.historial_ocupacion
TO viewer_pf;

GRANT SELECT (id, correo, nombre_completo, rol, numero_control_empleado, activo, creado_en)
    ON TABLE public.usuarios TO viewer_pf;

COMMIT;

\echo '=== [03_schema_parkflow] Creando esquema analítico en parkflow_analytics ==='
\connect parkflow_analytics

BEGIN;

CREATE TABLE IF NOT EXISTS public.metricas_horarias (
    id                      BIGSERIAL,
    codigo_zona             VARCHAR(32)  NOT NULL,
    fecha                   DATE         NOT NULL,
    hora                    SMALLINT     NOT NULL,
    franja_horaria          VARCHAR(15)  NOT NULL,
    ocupacion_promedio_pct  NUMERIC(5,2) NOT NULL,
    ocupacion_pico_pct      NUMERIC(5,2) NOT NULL,
    eventos_totales         INTEGER      NOT NULL DEFAULT 0,
    hubo_saturacion_90      BOOLEAN      NOT NULL DEFAULT FALSE,
    calculado_en            TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    CONSTRAINT pk_metricas_horarias PRIMARY KEY (id) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT uq_metricas_zona_fecha_hora UNIQUE (codigo_zona, fecha, hora) USING INDEX TABLESPACE ts_idx,
    CONSTRAINT ck_metricas_hora CHECK (hora >= 0 AND hora <= 23),
    CONSTRAINT ck_metricas_franja CHECK (franja_horaria IN ('Matutino', 'Vespertino', 'Nocturno')),
    CONSTRAINT ck_metricas_prom_pct CHECK (ocupacion_promedio_pct >= 0.00 AND ocupacion_promedio_pct <= 100.00),
    CONSTRAINT ck_metricas_pico_pct CHECK (ocupacion_pico_pct >= 0.00 AND ocupacion_pico_pct <= 100.00),
    CONSTRAINT ck_metricas_eventos CHECK (eventos_totales >= 0)
) TABLESPACE ts_analytics;

ALTER TABLE public.metricas_horarias OWNER TO dba_pf;

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC;

GRANT SELECT ON TABLE public.metricas_horarias TO viewer_pf;

COMMIT;

\connect parkflow_prod
\echo '=== [03_schema_parkflow] Distribución de tablas por tablespace en parkflow_prod ==='
SELECT schemaname, tablename, COALESCE(tablespace, 'ts_prod (default DB)') AS tablespace_asignado
FROM pg_tables
WHERE schemaname = 'public'
ORDER BY tablename;
