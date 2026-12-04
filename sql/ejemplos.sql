-- =============================================================================
-- ejemplos.sql  -  Consultas de negocio (modelo sección 8) con su interpretación
--
-- NO forma parte de la inicialización. Ejecutar a mano con psql sobre una base
-- ya cargada, por ejemplo:
--   docker compose exec db psql -U postgres -d gimnasio -f /docker-entrypoint-initdb.d/ejemplos.sql
--   psql "host=localhost dbname=gimnasio user=gym_api" -f sql/ejemplos.sql
--
-- Como el directorio sql/ se monta en /docker-entrypoint-initdb.d, el entrypoint
-- de la imagen oficial intentaría ejecutar también este archivo. El bloque
-- siguiente lo detecta (durante initdb el servidor temporal corre con
-- listen_addresses = '') y termina sin hacer nada.
--
-- Todas las consultas son de solo lectura y se ejecutan como lo haría la API
-- con el rol admin: BEGIN READ ONLY; SET LOCAL ROLE gym_admin; ... ROLLBACK.
-- Fechas y franjas horarias en America/Bogota.
-- =============================================================================
SELECT current_setting('listen_addresses') = '' AS gym_en_initdb \gset
\if :gym_en_initdb
\echo 'ejemplos.sql: se omite durante la inicialización de la base (no es parte de la carga).'
\q
\endif

\pset null '(nulo)'
SET TIME ZONE 'America/Bogota';

BEGIN READ ONLY;
SET LOCAL ROLE gym_admin;

-- -----------------------------------------------------------------------------
\echo '=== 1. Ocupación promedio por actividad y franja horaria (últimas 4 semanas) ==='
-- Pregunta: ¿qué combinaciones de actividad y horario llenan y cuáles sobran?
-- Interpretación: ocupacion_promedio_pct = reservas que ocuparon cupo / cupo,
-- promediado por clase. asistencia_pct = cuántos de los que reservaron vinieron.
-- Una franja con ocupación alta y asistencia baja indica reservas "fantasma"
-- (gente que bloquea cupo y no llega). Por debajo de ~30 % conviene reducir
-- cupo, mover la franja o reasignar el instructor. Excluye clases canceladas y futuras.
-- -----------------------------------------------------------------------------
SELECT actividad,
       CASE WHEN extract(hour FROM inicio AT TIME ZONE 'America/Bogota') < 12 THEN '1. mañana (antes de 12:00)'
            WHEN extract(hour FROM inicio AT TIME ZONE 'America/Bogota') < 17 THEN '2. tarde (12:00 a 16:59)'
            ELSE '3. noche (17:00 o después)'
       END                                                    AS franja,
       count(*)                                               AS clases,
       round(avg(porcentaje_ocupacion), 1)                    AS ocupacion_promedio_pct,
       round(avg(asistentes), 1)                              AS asistentes_promedio,
       round(100.0 * sum(asistentes) / NULLIF(sum(reservas_activas), 0), 1) AS asistencia_pct
  FROM vw_ocupacion_clases
 WHERE estado = 'programada'
   AND inicio >= now() - INTERVAL '28 days'
   AND inicio <  now()
 GROUP BY 1, 2
 ORDER BY ocupacion_promedio_pct DESC, actividad, franja;

-- -----------------------------------------------------------------------------
\echo '=== 2. Socios con membresía vigente y sin asistencias en 30 días (riesgo de abandono) ==='
-- Pregunta: ¿quién está pagando pero no viene?
-- Interpretación: son candidatos a una llamada de retención antes de que su
-- membresía venza. "nunca" significa que no tiene ninguna asistencia registrada.
-- Si además dias_restantes es bajo, es probable que no renueve.
-- -----------------------------------------------------------------------------
SELECT me.socio,
       me.plan,
       me.estado_calculado,
       me.fecha_fin,
       me.dias_restantes,
       ult.ultima_asistencia::date                            AS ultima_asistencia,
       COALESCE(((now() AT TIME ZONE 'America/Bogota')::date
                 - (ult.ultima_asistencia AT TIME ZONE 'America/Bogota')::date)::text || ' días',
                'nunca')                                      AS sin_venir_desde,
       fut.reservas_futuras
  FROM vw_membresias_estado me
  LEFT JOIN LATERAL (
        SELECT max(c.inicio) AS ultima_asistencia
          FROM reservas r JOIN clases c ON c.id_clase = r.id_clase
         WHERE r.id_socio = me.id_socio AND r.estado = 'asistio') ult ON true
  LEFT JOIN LATERAL (
        SELECT count(*) AS reservas_futuras
          FROM reservas r JOIN clases c ON c.id_clase = r.id_clase
         WHERE r.id_socio = me.id_socio AND r.estado = 'confirmada' AND c.inicio > now()) fut ON true
 WHERE me.estado_calculado IN ('vigente', 'por_vencer')
   AND NOT EXISTS (SELECT 1
                     FROM reservas r JOIN clases c ON c.id_clase = r.id_clase
                    WHERE r.id_socio = me.id_socio
                      AND r.estado = 'asistio'
                      AND c.inicio >= now() - INTERVAL '30 days')
 ORDER BY ult.ultima_asistencia NULLS FIRST, me.dias_restantes;

-- -----------------------------------------------------------------------------
\echo '=== 3. Ingresos por mes y por plan (demuestra el precio congelado, R01) ==='
-- Pregunta: ¿cuánto entró cada mes y por qué plan?
-- Interpretación: se suma lo efectivamente pagado (pagos.monto), no el precio
-- actual del plan. En los meses anteriores a la subida, el Mensual muestra
-- precio_min = precio_max = 120.000 aunque hoy cueste más (precio_actual_plan):
-- subir el precio no reescribe la historia. Las filas con plan = 'TOTAL MES'
-- son el subtotal del mes (GROUPING SETS).
-- -----------------------------------------------------------------------------
WITH movimientos AS (
    SELECT to_char(pa.fecha_pago AT TIME ZONE 'America/Bogota', 'YYYY-MM') AS mes,
           pl.nombre AS plan, pl.precio AS precio_actual, pa.monto, m.precio_acordado
      FROM pagos pa
      JOIN membresias m ON m.id_membresia = pa.id_membresia
      JOIN planes pl    ON pl.id_plan = m.id_plan
)
SELECT mes,
       CASE WHEN GROUPING(plan) = 1 THEN 'TOTAL MES' ELSE plan END AS plan,
       count(*)                 AS pagos,
       sum(monto)               AS ingresos_cop,
       min(precio_acordado)     AS precio_min,
       max(precio_acordado)     AS precio_max,
       CASE WHEN GROUPING(plan) = 0 THEN max(precio_actual) END AS precio_actual_plan
  FROM movimientos
 GROUP BY GROUPING SETS ((mes, plan), (mes))
 ORDER BY mes, GROUPING(plan), plan;

-- -----------------------------------------------------------------------------
\echo '=== 4. Recaudo por usuario que cobró y por método de pago ==='
-- Pregunta: ¿cuánto cobró cada usuario de caja y por qué medio? (cuadre de caja)
-- Interpretación: "(histórico sin registrar)" agrupa los pagos migrados que no
-- tienen usuario (solo existen en el seed). pct_del_total es la participación
-- de cada fila en el recaudo total. El efectivo es lo que debe estar en caja.
-- -----------------------------------------------------------------------------
SELECT COALESCE(u.login, '(histórico sin registrar)') AS cobrado_por,
       u.rol,
       pa.metodo,
       count(*)                                       AS pagos,
       sum(pa.monto)                                  AS recaudo_cop,
       round(100.0 * sum(pa.monto) / sum(sum(pa.monto)) OVER (), 1) AS pct_del_total
  FROM pagos pa
  LEFT JOIN usuarios u ON u.id_usuario = pa.id_usuario_registro
 GROUP BY 1, 2, 3
 ORDER BY cobrado_por, recaudo_cop DESC;

-- -----------------------------------------------------------------------------
\echo '=== 5. Tasa de no asistencia por socio (funciones de ventana) ==='
-- Pregunta: ¿quiénes reservan y no llegan, ocupando cupos que otros querían?
-- Interpretación: tasa_no_asistencia_pct = faltas / reservas ya cerradas
-- (asistio + no_asistio); las canceladas no cuentan porque liberaron el cupo.
-- puesto = RANK() (1 = peor tasa); cuartil = NTILE(4) (4 = el 25 % que más falta);
-- diferencia_vs_promedio compara con la tasa global del gimnasio (ventana sin
-- partición). Se exige un mínimo de 5 reservas cerradas para no sacar
-- conclusiones de muestras pequeñas.
-- -----------------------------------------------------------------------------
WITH base AS (
    SELECT r.id_socio,
           count(*) FILTER (WHERE r.estado IN ('asistio', 'no_asistio')) AS cerradas,
           count(*) FILTER (WHERE r.estado = 'no_asistio')               AS faltas,
           count(*) FILTER (WHERE r.estado = 'cancelada')                AS canceladas
      FROM reservas r
     GROUP BY r.id_socio
)
SELECT s.nombres || ' ' || s.apellidos                     AS socio,
       b.cerradas,
       b.faltas,
       b.canceladas,
       round(100.0 * b.faltas / b.cerradas, 1)             AS tasa_no_asistencia_pct,
       RANK()  OVER (ORDER BY b.faltas::numeric / b.cerradas DESC) AS puesto,
       NTILE(4) OVER (ORDER BY b.faltas::numeric / b.cerradas)     AS cuartil,
       round(100.0 * b.faltas / b.cerradas
             - 100.0 * sum(b.faltas) OVER () / sum(b.cerradas) OVER (), 1) AS diferencia_vs_promedio
  FROM base b
  JOIN socios s ON s.id_socio = b.id_socio
 WHERE b.cerradas >= 5
 ORDER BY puesto, socio;

-- -----------------------------------------------------------------------------
\echo '=== 6. Instructores ordenados por porcentaje de ocupación (últimas 4 semanas) ==='
-- Pregunta: ¿qué instructores llenan sus clases?
-- Interpretación: ocupacion_pct = cupos ocupados / cupos ofrecidos en todas sus
-- clases dictadas (pondera por tamaño de clase, a diferencia de promediar
-- porcentajes). asistencia_pct mide asistentes reales sobre cupos ofrecidos.
-- La diferencia entre ambas son reservas que no se presentaron.
-- -----------------------------------------------------------------------------
SELECT RANK() OVER (ORDER BY sum(reservas_activas)::numeric / sum(cupo_maximo) DESC) AS puesto,
       instructor,
       count(*)                                                    AS clases_dictadas,
       string_agg(DISTINCT actividad, ', ' ORDER BY actividad)    AS actividades,
       sum(cupo_maximo)                                            AS cupos_ofrecidos,
       sum(reservas_activas)                                       AS cupos_ocupados,
       round(100.0 * sum(reservas_activas) / sum(cupo_maximo), 1)  AS ocupacion_pct,
       round(100.0 * sum(asistentes) / sum(cupo_maximo), 1)        AS asistencia_pct
  FROM vw_ocupacion_clases
 WHERE estado = 'programada'
   AND inicio >= now() - INTERVAL '28 days'
   AND inicio <  now()
 GROUP BY instructor
 ORDER BY puesto;

-- -----------------------------------------------------------------------------
\echo '=== 7. Próximas clases con cupo (lo que ve recepción o un cliente) ==='
-- Interpretación: cupos_disponibles es global aunque quien consulte sea un
-- cliente (la vista agrega todas las reservas sin exponer quién reservó).
-- -----------------------------------------------------------------------------
SELECT id_clase, actividad, sede,
       to_char(inicio AT TIME ZONE 'America/Bogota', 'YYYY-MM-DD HH24:MI') AS inicio_local,
       instructor, cupo_maximo, reservas_activas, cupos_disponibles, porcentaje_ocupacion
  FROM vw_ocupacion_clases
 WHERE estado = 'programada'
   AND inicio > now()
   AND inicio < now() + INTERVAL '3 days'
   AND cupos_disponibles > 0
 ORDER BY inicio, sede;

-- -----------------------------------------------------------------------------
\echo '=== 8. Membresías por vencer (7 días o menos) y si ya tienen renovación ==='
-- Pregunta: ¿a quién hay que ofrecerle renovar esta semana?
-- Interpretación: renovacion_comprada = true indica que ya existe una membresía
-- futura no cancelada; esos socios no necesitan llamada.
-- -----------------------------------------------------------------------------
SELECT me.socio, me.plan, me.fecha_fin, me.dias_restantes,
       me.precio_acordado, me.precio_actual_plan,
       EXISTS (SELECT 1 FROM vw_membresias_estado f
                WHERE f.id_socio = me.id_socio AND f.estado_calculado = 'futura') AS renovacion_comprada
  FROM vw_membresias_estado me
 WHERE me.estado_calculado = 'por_vencer'
 ORDER BY me.fecha_fin, me.socio;

ROLLBACK;
