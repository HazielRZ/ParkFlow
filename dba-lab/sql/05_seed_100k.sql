-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2
-- Archivo: 05_seed_100k.sql
-- Objetivo: Carga determinista y reproducible (cero llamadas a random()):
--   - 4 zonas (C1-NORTE, C1-SUR, C1-EDIF-L con staff_only=true, C2-CENTRAL)
--   - 240 cajones (80 + 60 + 40 + 60)
--   - 50 usuarios institucionales (@morelia.tecnm.mx)
--   - Sesiones de acceso y alertas de saturación de referencia
--   - 100,000 registros en historial_ocupacion distribuidos en los últimos 90 días
--   - Agregados horarios base en parkflow_analytics.metricas_horarias
-- ============================================================================

\set ON_ERROR_STOP on

\connect parkflow_prod
\echo '=== [05_seed_100k] Sembrando zonas, 240 cajones, 50 usuarios y 100,000 eventos ==='

BEGIN;

-- 1. Insertar las 4 zonas oficiales del TecNM Campus Morelia
INSERT INTO public.zonas (
    id, codigo, parking_lot_id, nombre, campus, capacidad_total, staff_only, umbral_saturacion, camera_id, activa
) VALUES
    (1, 'C1-NORTE',   'ITM-CAMPUS1-EST-NORTE',   'Campus 1 — Estacionamiento Norte',            'Campus 1', 80, FALSE, 0.90, 'e6f4776b-3122-4a0b-857e-3c22db92dcb1', TRUE),
    (2, 'C1-SUR',     'ITM-CAMPUS1-EST-SUR',     'Campus 1 — Estacionamiento Sur',              'Campus 1', 60, FALSE, 0.90, 'b4c9210a-5122-4a0b-857e-3c22db92dc01', TRUE),
    (3, 'C1-EDIF-L',  'ITM-CAMPUS1-EST-EDIF-L',  'Campus 1 — Edificio L (Exclusivo Personal)',  'Campus 1', 40, TRUE,  0.90, 'd2e8451c-6122-4a0b-857e-3c22db92dc01', TRUE),
    (4, 'C2-CENTRAL', 'ITM-CAMPUS2-EST-CENTRAL', 'Campus 2 — Estacionamiento Central',          'Campus 2', 60, FALSE, 0.90, 'c9a7123d-7122-4a0b-857e-3c22db92dc01', TRUE)
ON CONFLICT (codigo) DO UPDATE SET
    parking_lot_id    = EXCLUDED.parking_lot_id,
    nombre            = EXCLUDED.nombre,
    campus            = EXCLUDED.campus,
    capacidad_total   = EXCLUDED.capacidad_total,
    staff_only        = EXCLUDED.staff_only,
    umbral_saturacion = EXCLUDED.umbral_saturacion,
    camera_id         = EXCLUDED.camera_id,
    activa            = EXCLUDED.activa;

SELECT setval(pg_get_serial_sequence('public.zonas', 'id'), (SELECT MAX(id) FROM public.zonas));

-- 2. Insertar exactamente 240 cajones deterministas (80 + 60 + 40 + 60)
WITH catalogo_zonas AS (
    SELECT 1 AS zona_id, 'N'  AS prefijo, 'c1-norte'   AS slug, 80 AS total,   0 AS base_offset, FALSE AS es_staff UNION ALL
    SELECT 2 AS zona_id, 'S'  AS prefijo, 'c1-sur'     AS slug, 60 AS total,  80 AS base_offset, FALSE AS es_staff UNION ALL
    SELECT 3 AS zona_id, 'L'  AS prefijo, 'c1-edif-l'  AS slug, 40 AS total, 140 AS base_offset, TRUE  AS es_staff UNION ALL
    SELECT 4 AS zona_id, 'C2' AS prefijo, 'c2-central' AS slug, 60 AS total, 180 AS base_offset, FALSE AS es_staff
),
serie_cajones AS (
    SELECT
        cz.base_offset + n AS id,
        cz.zona_id,
        cz.prefijo || '-' || lpad(n::text, 3, '0') AS codigo_cajon,
        'poly-' || cz.slug || '-' || lpad(n::text, 3, '0') AS polygon_id,
        CASE
            WHEN (n + cz.zona_id) % 10 IN (0, 1, 2, 3) THEN 'Libre'
            WHEN (n + cz.zona_id) % 10 = 4 THEN 'En maniobra'
            ELSE 'Ocupado'
        END AS estado,
        CASE
            WHEN cz.es_staff THEN 'staff'
            WHEN n <= 2 THEN 'accesible'
            WHEN n IN (3, 4) THEN 'motocicleta'
            ELSE 'general'
        END AS tipo_cajon,
        n
    FROM catalogo_zonas cz
    CROSS JOIN LATERAL generate_series(1, cz.total) AS n
)
INSERT INTO public.cajones (
    id, zona_id, codigo_cajon, polygon_id, estado, tipo_cajon, tipo_vehiculo, confianza, iou_ratio, coordenadas_poligono, activo
)
SELECT
    sc.id,
    sc.zona_id,
    sc.codigo_cajon,
    sc.polygon_id,
    sc.estado,
    sc.tipo_cajon,
    CASE
        WHEN sc.estado = 'Libre' THEN NULL
        WHEN sc.tipo_cajon = 'motocicleta' THEN 'motorcycle'
        WHEN sc.id % 17 = 0 THEN 'truck'
        WHEN sc.id % 29 = 0 THEN 'bus'
        ELSE 'car'
    END AS tipo_vehiculo,
    ROUND((0.890 + ((sc.id % 10) * 0.010))::numeric, 3) AS confianza,
    CASE
        WHEN sc.estado = 'Libre'       THEN ROUND((0.010 + ((sc.id % 8) * 0.015))::numeric, 3)
        WHEN sc.estado = 'En maniobra' THEN ROUND((0.250 + ((sc.id % 5) * 0.045))::numeric, 3)
        ELSE                                ROUND((0.720 + ((sc.id % 6) * 0.040))::numeric, 3)
    END AS iou_ratio,
    jsonb_build_array(
        jsonb_build_array((sc.n - 1) * 25, (sc.zona_id - 1) * 50),
        jsonb_build_array((sc.n - 1) * 25 + 20, (sc.zona_id - 1) * 50),
        jsonb_build_array((sc.n - 1) * 25 + 20, (sc.zona_id - 1) * 50 + 40),
        jsonb_build_array((sc.n - 1) * 25, (sc.zona_id - 1) * 50 + 40)
    ) AS coordenadas_poligono,
    TRUE
FROM serie_cajones sc
ON CONFLICT (polygon_id) DO NOTHING;

SELECT setval(pg_get_serial_sequence('public.cajones', 'id'), (SELECT MAX(id) FROM public.cajones));

-- 3. Insertar exactamente 50 usuarios ficticios con correo institucional @morelia.tecnm.mx
INSERT INTO public.usuarios (
    id, correo, nombre_completo, password_hash, rol, numero_control_empleado, activo, creado_en
)
SELECT
    u AS id,
    CASE
        WHEN u <= 2  THEN 'admin' || lpad(u::text, 2, '0') || '@morelia.tecnm.mx'
        WHEN u <= 6  THEN 'vigilancia' || lpad(u::text, 2, '0') || '@morelia.tecnm.mx'
        WHEN u <= 14 THEN 'docente' || lpad(u::text, 2, '0') || '@morelia.tecnm.mx'
        WHEN u <= 20 THEN 'administrativo' || lpad(u::text, 2, '0') || '@morelia.tecnm.mx'
        ELSE              'l2212' || lpad(u::text, 4, '0') || '@morelia.tecnm.mx'
    END AS correo,
    CASE
        WHEN u <= 2  THEN 'Administrador TI ParkFlow ' || lpad(u::text, 2, '0')
        WHEN u <= 6  THEN 'Oficial Vigilancia ITM ' || lpad(u::text, 2, '0')
        WHEN u <= 14 THEN 'Docente Investigador ITM ' || lpad(u::text, 2, '0')
        WHEN u <= 20 THEN 'Personal Administrativo ITM ' || lpad(u::text, 2, '0')
        ELSE              'Estudiante ISC TecNM ' || lpad(u::text, 2, '0')
    END AS nombre_completo,
    '$2b$12$' || substr(md5('parkflow_tecnm_seed_user_' || u::text), 1, 22)
              || substr(md5('hash_tail_' || u::text), 1, 31) AS password_hash,
    CASE
        WHEN u <= 2  THEN 'Administrador'
        WHEN u <= 6  THEN 'Vigilancia'
        WHEN u <= 14 THEN 'Docente'
        WHEN u <= 20 THEN 'Administrativo'
        ELSE              'Estudiante'
    END AS rol,
    CASE
        WHEN u <= 20 THEN 'EMP-ITM-' || lpad(u::text, 4, '0')
        ELSE              '2212' || lpad(u::text, 4, '0')
    END AS numero_control_empleado,
    TRUE AS activo,
    date_trunc('day', CURRENT_TIMESTAMP) - ((60 - u) * INTERVAL '1 day') AS creado_en
FROM generate_series(1, 50) AS u
ON CONFLICT (correo) DO NOTHING;

SELECT setval(pg_get_serial_sequence('public.usuarios', 'id'), (SELECT MAX(id) FROM public.usuarios));

-- 4. Insertar sesiones de acceso de muestra (25 sesiones deterministas)
INSERT INTO public.sesiones_acceso (
    usuario_id, zona_id, token_jti, ip_origen, agente_usuario, inicio_en, expira_en, cerrada_en, activa
)
SELECT
    s AS usuario_id,
    ((s - 1) % 4) + 1 AS zona_id,
    (
        substr(md5('jti_' || s::text), 1, 8) || '-' ||
        substr(md5('jti_' || s::text), 9, 4) || '-4' ||
        substr(md5('jti_' || s::text), 14, 3) || '-a' ||
        substr(md5('jti_' || s::text), 18, 3) || '-' ||
        substr(md5('jti_' || s::text), 21, 12)
    )::uuid AS token_jti,
    ('10.28.' || ((s % 4) + 1)::text || '.' || (10 + s)::text)::inet AS ip_origen,
    'ParkFlow-PWA/1.0 (TecNM Morelia)' AS agente_usuario,
    date_trunc('hour', CURRENT_TIMESTAMP) - (s * INTERVAL '2 hours') AS inicio_en,
    date_trunc('hour', CURRENT_TIMESTAMP) - (s * INTERVAL '2 hours') + INTERVAL '8 hours' AS expira_en,
    CASE WHEN s > 10 THEN date_trunc('hour', CURRENT_TIMESTAMP) - (s * INTERVAL '2 hours') + INTERVAL '3 hours' ELSE NULL END AS cerrada_en,
    (s <= 10) AS activa
FROM generate_series(1, 25) AS s
ON CONFLICT (token_jti) DO NOTHING;

-- 5. Insertar alertas de saturación deterministas en picos históricos (>= 90%)
INSERT INTO public.alertas_saturacion (
    zona_id, porcentaje_ocupacion, cajones_ocupados, capacidad_zona, nivel, estado_alerta, generada_en, resuelta_en
)
SELECT
    z.id AS zona_id,
    ROUND((90.00 + ((a % 8) * 1.15))::numeric, 2) AS porcentaje_ocupacion,
    LEAST(z.capacidad_total, CEIL(z.capacidad_total * (0.90 + ((a % 8) * 0.01)))::int) AS cajones_ocupados,
    z.capacidad_total AS capacidad_zona,
    CASE WHEN (a % 3) = 0 THEN 'saturada' ELSE 'critica' END AS nivel,
    CASE WHEN a <= 4 THEN 'activa' ELSE 'resuelta' END AS estado_alerta,
    date_trunc('day', CURRENT_TIMESTAMP) - (a * INTERVAL '3 days') + INTERVAL '9 hours' AS generada_en,
    CASE
        WHEN a <= 4 THEN NULL
        ELSE date_trunc('day', CURRENT_TIMESTAMP) - (a * INTERVAL '3 days') + INTERVAL '11 hours'
    END AS resuelta_en
FROM generate_series(1, 24) AS a
JOIN public.zonas z ON z.id = ((a - 1) % 4) + 1
WHERE NOT EXISTS (SELECT 1 FROM public.alertas_saturacion LIMIT 1);

-- 6. Insertar exactamente 100,000 eventos deterministas en historial_ocupacion (últimos 90 días)
-- Paso temporal exacto: 90 días = 7,776,000 segundos -> 77.76 segundos por evento.
WITH ancla AS (
    SELECT date_trunc('hour', CURRENT_TIMESTAMP) AS ts_fin
),
eventos_crudos AS (
    SELECT
        g,
        (a.ts_fin - (((100000 - g) * 77.76) * INTERVAL '1 second')) AS registrado_en,
        ((g - 1) % 240) + 1 AS cajon_id,
        CASE
            WHEN ((g - 1) % 240) + 1 <= 80  THEN 1
            WHEN ((g - 1) % 240) + 1 <= 140 THEN 2
            WHEN ((g - 1) % 240) + 1 <= 180 THEN 3
            ELSE 4
        END AS zona_id
    FROM generate_series(1, 100000) AS g
    CROSS JOIN ancla a
    WHERE NOT EXISTS (SELECT 1 FROM public.historial_ocupacion LIMIT 1)
),
eventos_enriquecidos AS (
    SELECT
        ec.g,
        ec.cajon_id,
        ec.zona_id,
        ec.registrado_en,
        EXTRACT(HOUR FROM ec.registrado_en AT TIME ZONE 'America/Mexico_City')::int AS hora_local,
        EXTRACT(ISODOW FROM ec.registrado_en AT TIME ZONE 'America/Mexico_City')::int AS dia_semana
    FROM eventos_crudos ec
),
eventos_calculados AS (
    SELECT
        ee.g,
        ee.cajon_id,
        ee.zona_id,
        ee.registrado_en,
        CASE
            WHEN ee.hora_local BETWEEN 7 AND 13  THEN 'Matutino'
            WHEN ee.hora_local BETWEEN 14 AND 20 THEN 'Vespertino'
            ELSE 'Nocturno'
        END AS franja_horaria,
        -- Curva determinista con picos >= 90% en horario pico escolar (L-V 08..11 y 17..19)
        CASE
            WHEN ee.dia_semana <= 5 AND ee.hora_local BETWEEN 8 AND 11 AND ee.zona_id IN (1, 2)
                THEN ROUND((90.20 + ((ee.g % 19) * 0.48))::numeric, 2)
            WHEN ee.dia_semana <= 5 AND ee.hora_local BETWEEN 17 AND 19 AND ee.zona_id IN (1, 4)
                THEN ROUND((89.50 + ((ee.g % 17) * 0.55))::numeric, 2)
            WHEN ee.dia_semana <= 5 AND ee.hora_local BETWEEN 7 AND 20
                THEN ROUND((58.00 + ((ee.g % 27) * 1.15))::numeric, 2)
            ELSE
                ROUND((10.00 + ((ee.g % 20) * 1.10))::numeric, 2)
        END AS porcentaje_zona,
        ee.hora_local,
        ee.dia_semana
    FROM eventos_enriquecidos ee
)
INSERT INTO public.historial_ocupacion (
    cajon_id,
    zona_id,
    estado,
    franja_horaria,
    porcentaje_zona,
    confianza,
    iou_ratio,
    tipo_vehiculo,
    fuente,
    registrado_en
)
SELECT
    ec.cajon_id,
    ec.zona_id,
    CASE
        WHEN ec.porcentaje_zona >= 90.00 THEN
            CASE
                WHEN ec.g % 20 = 0 THEN 'Libre'
                WHEN ec.g % 20 = 1 THEN 'En maniobra'
                ELSE 'Ocupado'
            END
        WHEN ec.porcentaje_zona >= 55.00 THEN
            CASE
                WHEN ec.g % 10 IN (0, 1, 2) THEN 'Libre'
                WHEN ec.g % 10 = 3 THEN 'En maniobra'
                ELSE 'Ocupado'
            END
        ELSE
            CASE
                WHEN ec.g % 10 IN (0, 1) THEN 'Ocupado'
                WHEN ec.g % 10 = 2 THEN 'En maniobra'
                ELSE 'Libre'
            END
    END AS estado,
    ec.franja_horaria,
    LEAST(100.00, ec.porcentaje_zona) AS porcentaje_zona,
    ROUND((0.860 + ((ec.g % 14) * 0.010))::numeric, 3) AS confianza,
    CASE
        WHEN (ec.porcentaje_zona >= 90.00 AND ec.g % 20 = 0)
          OR (ec.porcentaje_zona >= 55.00 AND ec.porcentaje_zona < 90.00 AND ec.g % 10 IN (0, 1, 2))
          OR (ec.porcentaje_zona < 55.00 AND ec.g % 10 NOT IN (0, 1, 2))
            THEN ROUND((0.010 + ((ec.g % 9) * 0.015))::numeric, 3)
        WHEN (ec.porcentaje_zona >= 90.00 AND ec.g % 20 = 1)
          OR (ec.porcentaje_zona >= 55.00 AND ec.porcentaje_zona < 90.00 AND ec.g % 10 = 3)
          OR (ec.porcentaje_zona < 55.00 AND ec.g % 10 = 2)
            THEN ROUND((0.240 + ((ec.g % 6) * 0.040))::numeric, 3)
        ELSE
            ROUND((0.700 + ((ec.g % 7) * 0.040))::numeric, 3)
    END AS iou_ratio,
    CASE
        WHEN (ec.porcentaje_zona >= 90.00 AND ec.g % 20 = 0)
          OR (ec.porcentaje_zona >= 55.00 AND ec.porcentaje_zona < 90.00 AND ec.g % 10 IN (0, 1, 2))
          OR (ec.porcentaje_zona < 55.00 AND ec.g % 10 NOT IN (0, 1, 2))
            THEN NULL
        WHEN ec.g % 19 = 0 THEN 'motorcycle'
        WHEN ec.g % 23 = 0 THEN 'truck'
        WHEN ec.g % 47 = 0 THEN 'bus'
        ELSE 'car'
    END AS tipo_vehiculo,
    CASE WHEN ec.g % 50 = 0 THEN 'manual' ELSE 'cv' END AS fuente,
    ec.registrado_en
FROM eventos_calculados ec;

COMMIT;

\echo '=== [05_seed_100k] Conteos verificados en parkflow_prod ==='
SELECT
    (SELECT COUNT(*) FROM public.zonas)               AS total_zonas,
    (SELECT COUNT(*) FROM public.cajones)             AS total_cajones,
    (SELECT COUNT(*) FROM public.usuarios)            AS total_usuarios,
    (SELECT COUNT(*) FROM public.historial_ocupacion) AS total_historial_100k,
    (SELECT COUNT(*) FROM audit.bitacora_cambios)     AS registros_bitacora_seed;

-- 7. Poblar métricas resumidas deterministas en parkflow_analytics.metricas_horarias (últimos 30 días)
\connect parkflow_analytics
\echo '=== [05_seed_100k] Poblando metricas_horarias en parkflow_analytics ==='

BEGIN;

WITH zonas_cat AS (
    SELECT 1 AS idx, 'C1-NORTE'   AS codigo_zona UNION ALL
    SELECT 2 AS idx, 'C1-SUR'     AS codigo_zona UNION ALL
    SELECT 3 AS idx, 'C1-EDIF-L'  AS codigo_zona UNION ALL
    SELECT 4 AS idx, 'C2-CENTRAL' AS codigo_zona
),
dias AS (
    SELECT (CURRENT_DATE - d)::date AS fecha, d
    FROM generate_series(0, 29) AS d
),
horas AS (
    SELECT h AS hora
    FROM generate_series(0, 23) AS h
)
INSERT INTO public.metricas_horarias (
    codigo_zona,
    fecha,
    hora,
    franja_horaria,
    ocupacion_promedio_pct,
    ocupacion_pico_pct,
    eventos_totales,
    hubo_saturacion_90
)
SELECT
    z.codigo_zona,
    d.fecha,
    h.hora,
    CASE
        WHEN h.hora BETWEEN 7 AND 13  THEN 'Matutino'
        WHEN h.hora BETWEEN 14 AND 20 THEN 'Vespertino'
        ELSE 'Nocturno'
    END AS franja_horaria,
    CASE
        WHEN EXTRACT(ISODOW FROM d.fecha) <= 5 AND h.hora BETWEEN 8 AND 11 AND z.idx IN (1, 2)
            THEN ROUND((88.50 + ((d.d + z.idx) % 6) * 1.20)::numeric, 2)
        WHEN EXTRACT(ISODOW FROM d.fecha) <= 5 AND h.hora BETWEEN 17 AND 19 AND z.idx IN (1, 4)
            THEN ROUND((87.00 + ((d.d + z.idx) % 6) * 1.35)::numeric, 2)
        WHEN h.hora BETWEEN 7 AND 20
            THEN ROUND((54.00 + ((d.d + h.hora + z.idx) % 15) * 1.60)::numeric, 2)
        ELSE
            ROUND((12.00 + ((d.d + h.hora) % 10) * 1.10)::numeric, 2)
    END AS ocupacion_promedio_pct,
    CASE
        WHEN EXTRACT(ISODOW FROM d.fecha) <= 5 AND h.hora BETWEEN 8 AND 11 AND z.idx IN (1, 2)
            THEN ROUND((93.50 + ((d.d + z.idx) % 5) * 1.10)::numeric, 2)
        WHEN EXTRACT(ISODOW FROM d.fecha) <= 5 AND h.hora BETWEEN 17 AND 19 AND z.idx IN (1, 4)
            THEN ROUND((91.80 + ((d.d + z.idx) % 5) * 1.25)::numeric, 2)
        WHEN h.hora BETWEEN 7 AND 20
            THEN ROUND((65.00 + ((d.d + h.hora + z.idx) % 14) * 1.50)::numeric, 2)
        ELSE
            ROUND((18.00 + ((d.d + h.hora) % 10) * 1.30)::numeric, 2)
    END AS ocupacion_pico_pct,
    40 + ((d.d * 7 + h.hora * 3 + z.idx) % 35) AS eventos_totales,
    (
        EXTRACT(ISODOW FROM d.fecha) <= 5
        AND (
            (h.hora BETWEEN 8 AND 11 AND z.idx IN (1, 2))
            OR (h.hora BETWEEN 17 AND 19 AND z.idx IN (1, 4))
        )
    ) AS hubo_saturacion_90
FROM zonas_cat z
CROSS JOIN dias d
CROSS JOIN horas h
ON CONFLICT (codigo_zona, fecha, hora) DO NOTHING;

COMMIT;

SELECT COUNT(*) AS total_metricas_horarias FROM public.metricas_horarias;
