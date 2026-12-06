-- ============================================================================
-- ParkFlow ABD Docker Lab — Fase 2 (Unidad 4: Optimización y Mantenimiento)
-- Archivo: 06_indices_mantenimiento.sql
-- Objetivo:
--   1) Evaluar con EXPLAIN (ANALYZE, BUFFERS) la consulta costosa de ocupación
--      promedio y picos >= 90% por zona y franja horaria ANTES del índice.
--   2) Crear el índice compuesto cubriente en el tablespace dedicado ts_idx.
--   3) Ejecutar VACUUM ANALYZE para actualizar estadísticas y Visibility Map.
--   4) Evaluar nuevamente con EXPLAIN (ANALYZE, BUFFERS) DESPUÉS del índice.
--   5) Ejecutar REINDEX INDEX CONCURRENTLY sin bloquear operaciones concurrentes.
-- Nota DBA: VACUUM ANALYZE y REINDEX INDEX CONCURRENTLY requieren modo autocommit
--           (fuera de bloques BEGIN/COMMIT).
-- ============================================================================

\set ON_ERROR_STOP on
\timing on

\connect parkflow_prod

-- Garantizar estado limpio y reproducible del benchmark si se re-ejecuta el script
DROP INDEX IF EXISTS public.idx_historial_zona_franja_fecha_cov;
ANALYZE public.zonas;
ANALYZE public.historial_ocupacion;

\echo '=== [06_indices] 1. Resultado funcional: Ocupación promedio y picos >= 90% por zona/franja (últimos 21 días) ==='
WITH ventanas_horarias AS (
    SELECT
        h.zona_id,
        h.franja_horaria,
        date_trunc('hour', h.registrado_en) AS hora_ventana,
        AVG(h.porcentaje_zona) AS promedio_hora_pct,
        MAX(h.porcentaje_zona) AS pico_hora_pct,
        COUNT(*) FILTER (WHERE h.estado = 'Ocupado') AS eventos_ocupado,
        COUNT(*) AS total_eventos_hora
    FROM public.historial_ocupacion h
    WHERE h.franja_horaria IN ('Matutino', 'Vespertino')
      AND h.registrado_en >= CURRENT_TIMESTAMP - INTERVAL '21 days'
    GROUP BY h.zona_id, h.franja_horaria, date_trunc('hour', h.registrado_en)
)
SELECT
    z.codigo AS zona,
    z.campus,
    vh.franja_horaria,
    ROUND(AVG(vh.promedio_hora_pct)::numeric, 2) AS ocupacion_promedio_pct,
    ROUND(MAX(vh.pico_hora_pct)::numeric, 2)     AS pico_maximo_pct,
    COUNT(*) FILTER (WHERE vh.pico_hora_pct >= 90.00) AS horas_pico_90_pct,
    SUM(vh.total_eventos_hora) AS eventos_analizados
FROM ventanas_horarias vh
JOIN public.zonas z ON z.id = vh.zona_id
GROUP BY z.codigo, z.campus, vh.franja_horaria
ORDER BY z.codigo, vh.franja_horaria;

\echo '=== [06_indices] 2. EXPLAIN (ANALYZE, BUFFERS) ANTES del índice compuesto (Seq Scan esperado) ==='
EXPLAIN (ANALYZE, BUFFERS)
WITH ventanas_horarias AS (
    SELECT
        h.zona_id,
        h.franja_horaria,
        date_trunc('hour', h.registrado_en) AS hora_ventana,
        AVG(h.porcentaje_zona) AS promedio_hora_pct,
        MAX(h.porcentaje_zona) AS pico_hora_pct,
        COUNT(*) FILTER (WHERE h.estado = 'Ocupado') AS eventos_ocupado,
        COUNT(*) AS total_eventos_hora
    FROM public.historial_ocupacion h
    WHERE h.franja_horaria IN ('Matutino', 'Vespertino')
      AND h.registrado_en >= CURRENT_TIMESTAMP - INTERVAL '21 days'
    GROUP BY h.zona_id, h.franja_horaria, date_trunc('hour', h.registrado_en)
)
SELECT
    z.codigo AS zona,
    vh.franja_horaria,
    ROUND(AVG(vh.promedio_hora_pct)::numeric, 2) AS ocupacion_promedio_pct,
    ROUND(MAX(vh.pico_hora_pct)::numeric, 2)     AS pico_maximo_pct,
    COUNT(*) FILTER (WHERE vh.pico_hora_pct >= 90.00) AS horas_pico_90_pct
FROM ventanas_horarias vh
JOIN public.zonas z ON z.id = vh.zona_id
GROUP BY z.codigo, vh.franja_horaria
ORDER BY z.codigo, vh.franja_horaria;

\echo '=== [06_indices] 3. Creando índice compuesto cubriente en TABLESPACE ts_idx ==='
CREATE INDEX idx_historial_zona_franja_fecha_cov
    ON public.historial_ocupacion (zona_id, franja_horaria, registrado_en DESC)
    INCLUDE (estado, porcentaje_zona)
    TABLESPACE ts_idx;

-- Mantener propiedad coherente con dba_pf
ALTER INDEX public.idx_historial_zona_franja_fecha_cov OWNER TO dba_pf;

\echo '=== [06_indices] 4. Ejecutando VACUUM ANALYZE para actualizar estadísticas y Visibility Map ==='
VACUUM (ANALYZE) public.zonas;
VACUUM (ANALYZE) public.cajones;
VACUUM (ANALYZE) public.historial_ocupacion;

\echo '=== [06_indices] 5. EXPLAIN (ANALYZE, BUFFERS) DESPUÉS del índice en ts_idx (Index Only Scan esperado) ==='
EXPLAIN (ANALYZE, BUFFERS)
WITH ventanas_horarias AS (
    SELECT
        h.zona_id,
        h.franja_horaria,
        date_trunc('hour', h.registrado_en) AS hora_ventana,
        AVG(h.porcentaje_zona) AS promedio_hora_pct,
        MAX(h.porcentaje_zona) AS pico_hora_pct,
        COUNT(*) FILTER (WHERE h.estado = 'Ocupado') AS eventos_ocupado,
        COUNT(*) AS total_eventos_hora
    FROM public.historial_ocupacion h
    WHERE h.franja_horaria IN ('Matutino', 'Vespertino')
      AND h.registrado_en >= CURRENT_TIMESTAMP - INTERVAL '21 days'
    GROUP BY h.zona_id, h.franja_horaria, date_trunc('hour', h.registrado_en)
)
SELECT
    z.codigo AS zona,
    vh.franja_horaria,
    ROUND(AVG(vh.promedio_hora_pct)::numeric, 2) AS ocupacion_promedio_pct,
    ROUND(MAX(vh.pico_hora_pct)::numeric, 2)     AS pico_maximo_pct,
    COUNT(*) FILTER (WHERE vh.pico_hora_pct >= 90.00) AS horas_pico_90_pct
FROM ventanas_horarias vh
JOIN public.zonas z ON z.id = vh.zona_id
GROUP BY z.codigo, vh.franja_horaria
ORDER BY z.codigo, vh.franja_horaria;

\echo '=== [06_indices] 6. Ejecutando REINDEX INDEX CONCURRENTLY en ts_idx ==='
REINDEX INDEX CONCURRENTLY public.idx_historial_zona_franja_fecha_cov;

\echo '=== [06_indices] 7. Verificación del índice en catálogo y tamaño en disco ==='
SELECT
    i.schemaname,
    i.tablename,
    i.indexname,
    i.tablespace,
    pg_size_pretty(pg_relation_size(c.oid)) AS index_size,
    ix.indisvalid AS indice_valido
FROM pg_indexes i
JOIN pg_class c ON c.relname = i.indexname
JOIN pg_index ix ON ix.indexrelid = c.oid
WHERE i.indexname = 'idx_historial_zona_franja_fecha_cov';
