-- =============================================================================
-- 05_views.sql  -  Vistas (modelo 6.3)
-- Ejecuta: superusuario, que asume gym_owner. Orden: 6 de 9.
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- vw_ocupacion_clases  (clases + actividades + sedes + instructores + reservas)
-- security_invoker = off A PROPÓSITO: la vista pertenece a gym_owner, que no está
-- sujeto a RLS (no hay FORCE), así que agrega TODAS las reservas aunque consulte
-- un cliente. Solo expone conteos y el nombre del instructor: ningún dato de
-- socios, ni documento o email de instructores. Con security_invoker = on el
-- cliente vería una ocupación falsa (solo sus reservas).
-- El conteo usa LATERAL para que un filtro sobre clases (p. ej. por inicio)
-- llegue a ix_reservas_clase_activas clase por clase.
-- ---------------------------------------------------------------------------
CREATE VIEW vw_ocupacion_clases
WITH (security_invoker = off)
AS
SELECT c.id_clase,
       a.nombre                              AS actividad,
       a.intensidad,
       s.nombre                              AS sede,
       s.ciudad,
       (i.nombres || ' ' || i.apellidos)::varchar(121) AS instructor,
       c.inicio,
       c.fin,
       c.estado,
       c.cupo_maximo,
       r.reservas_activas,
       r.asistentes,
       CASE WHEN c.estado = 'cancelada' THEN 0
            ELSE GREATEST(c.cupo_maximo - r.reservas_activas, 0)
       END::integer                          AS cupos_disponibles,
       round(100.0 * r.reservas_activas / c.cupo_maximo, 1)::numeric(5,1) AS porcentaje_ocupacion
  FROM clases c
  JOIN actividades  a ON a.id_actividad  = c.id_actividad
  JOIN sedes        s ON s.id_sede       = c.id_sede
  JOIN instructores i ON i.id_instructor = c.id_instructor
  CROSS JOIN LATERAL (
        SELECT count(*)::integer                                   AS reservas_activas,
               (count(*) FILTER (WHERE rr.estado = 'asistio'))::integer AS asistentes
          FROM reservas rr
         WHERE rr.id_clase = c.id_clase
           AND rr.estado <> 'cancelada'          -- ocupan cupo: confirmada, asistio, no_asistio
  ) r;

COMMENT ON VIEW vw_ocupacion_clases IS
    'Ocupación global por clase (conteos de todas las reservas, sin datos personales). '
    'reservas_activas = confirmada+asistio+no_asistio; cupos_disponibles = 0 si la clase está cancelada.';

-- ---------------------------------------------------------------------------
-- vw_membresias_estado  (membresias + socios + planes + pagos) = estado de cuenta
-- security_invoker = on: contiene datos personales y de dinero, así que respeta
-- RLS. Admin y recepción ven todas las filas; un cliente solo las suyas.
-- estado_calculado:
--   cancelada   estado = 'cancelada'
--   vigente     vigente hoy según fn_membresia_vigente (R07) y faltan más de 7 días
--   por_vencer  vigente hoy y fecha_fin - hoy <= 7
--   futura      fecha_inicio > hoy
--   vencida     fecha_fin < hoy
-- dias_restantes = fecha_fin - hoy (0 = vence hoy); 0 para vencidas y canceladas.
-- "hoy" es la fecha en America/Bogota (R20).
-- ---------------------------------------------------------------------------
CREATE VIEW vw_membresias_estado
WITH (security_invoker = on)
AS
SELECT m.id_membresia,
       m.id_socio,
       (s.nombres || ' ' || s.apellidos)::varchar(121) AS socio,
       s.documento,
       p.nombre                                AS plan,
       m.precio_acordado,
       p.precio                                AS precio_actual_plan,
       m.fecha_inicio,
       m.fecha_fin,
       (m.fecha_fin - m.fecha_inicio + 1)      AS duracion_dias,
       (CASE
            WHEN m.estado = 'cancelada' THEN 'cancelada'
            WHEN fn_membresia_vigente(m.id_socio, h.hoy) = m.id_membresia THEN
                 CASE WHEN m.fecha_fin - h.hoy <= 7 THEN 'por_vencer' ELSE 'vigente' END
            WHEN m.fecha_inicio > h.hoy THEN 'futura'
            ELSE 'vencida'
        END)::varchar(10)                      AS estado_calculado,
       CASE WHEN m.estado = 'cancelada' OR m.fecha_fin < h.hoy THEN 0
            ELSE m.fecha_fin - h.hoy
       END                                     AS dias_restantes,
       pg.total_pagado,
       (m.precio_acordado - pg.total_pagado)::numeric(12,2) AS saldo_pendiente
  FROM membresias m
  JOIN socios s ON s.id_socio = m.id_socio
  JOIN planes p ON p.id_plan  = m.id_plan
  CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
  CROSS JOIN LATERAL (
        SELECT COALESCE(sum(pa.monto), 0)::numeric(12,2) AS total_pagado
          FROM pagos pa
         WHERE pa.id_membresia = m.id_membresia
  ) pg;

COMMENT ON VIEW vw_membresias_estado IS
    'Estado de cuenta por membresía (respeta RLS). Muestra precio_acordado junto a precio_actual_plan (R01).';

RESET ROLE;
