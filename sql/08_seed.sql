-- =============================================================================
-- 08_seed.sql  -  Datos de ejemplo FICTICIOS para desarrollo y demostración
-- Ejecuta: superusuario, que asume gym_owner (D11). Orden: 9 de 9.
--
-- Todas las fechas son RELATIVAS al día de la carga (hoy en America/Bogota), de
-- modo que la demostración de la sección 9 del modelo funciona cualquier día:
--   * Spinning de MAÑANA 07:00 en Sede Norte, cupo 3, 2 reservas confirmadas.
--   * Yoga de MAÑANA 18:00 en Sede Norte con cupo libre ("otra clase").
--   * Funcional de MAÑANA 19:00 en Sede Norte, cupo 4, 3 reservas (último cupo
--     para la prueba de concurrencia del paso opcional A).
--   * Ana: Mensual vigente (vence en 19 días), sin reserva en el Spinning.
--   * Bruno: Mensual vigente que vence en 3 días (por_vencer).
--   * Carla: Mensual vencida hace 16 días.
--   * Historia de ~10 meses: membresías antiguas del plan Mensual a 120.000
--     insertadas ANTES de subir el precio a 135.000 (hace 50 días), porque el
--     trigger toma el precio vigente al insertar (R01).
--   * 5 semanas de clases pasadas con asistencias y faltas, y una semana futura.
--
-- Si la base se inicializa y se usa días después, "mañana" ya no coincide:
-- recrear la base (volumen nuevo) para refrescar la demostración.
--
-- Credenciales de la tabla 7.5: SOLO DESARROLLO LOCAL. Se crean con
-- sp_crear_usuario, así que se almacena únicamente el hash bcrypt.
-- =============================================================================
SET ROLE gym_owner;
SET TIME ZONE 'America/Bogota';

BEGIN;

-- ---------------------------------------------------------------------------
-- Catálogos
-- ---------------------------------------------------------------------------
INSERT INTO sedes (nombre, direccion, ciudad, telefono, activa) VALUES
    ('Sede Norte',     'Calle 140 # 15-20',        'Bogotá',   '6015550101', true),
    ('Sede Chapinero', 'Carrera 7 # 60-15',        'Bogotá',   '6015550102', true),
    ('Sede Laureles',  'Circular 4 # 70-10',       'Medellín', '6045550103', true),
    ('Sede Suba',      'Avenida Suba # 100-50',    'Bogotá',   NULL,         false);  -- cerrada: baja lógica

-- Precio INICIAL del Mensual: 120.000. Se sube a 135.000 más abajo.
INSERT INTO planes (nombre, descripcion, precio, duracion_dias, activo) VALUES
    ('Mensual',    'Acceso ilimitado a todas las sedes y clases durante 30 días.',  120000.00,  30, true),
    ('Trimestral', 'Acceso ilimitado durante 90 días.',                             330000.00,  90, true),
    ('Anual',      'Acceso ilimitado durante 365 días.',                           1150000.00, 365, true),
    ('Quincenal',  'Plan descontinuado: ya no se vende.',                            70000.00,  15, false);

INSERT INTO actividades (nombre, descripcion, intensidad) VALUES
    ('Spinning',  'Ciclismo estacionario con música.',          'alta'),
    ('Yoga',      'Posturas, respiración y flexibilidad.',      'baja'),
    ('Funcional', 'Circuitos de fuerza y resistencia.',         'alta'),
    ('Pilates',   'Control postural y fortalecimiento de core.', 'media'),
    ('Zumba',     'Baile aeróbico.',                            'media');

INSERT INTO instructores (documento, nombres, apellidos, email, especialidad, activo) VALUES
    ('1010101010', 'Mateo',     'Rojas',   'mateo.rojas@gimnasio.example',     'Spinning y funcional',    true),
    ('1020202020', 'Sofía',     'Herrera', 'sofia.herrera@gimnasio.example',   'Yoga',                    true),
    ('1030303030', 'Valentina', 'Castro',  'valentina.castro@gimnasio.example','Pilates y zumba',         true),
    ('1040404040', 'Andrés',    'Molina',  'andres.molina@gimnasio.example',   'Entrenamiento funcional', true),
    ('1050505050', 'Camila',    'Ortiz',   'camila.ortiz@gimnasio.example',    'Yoga y spinning',         true),
    ('1060606060', 'Ricardo',   'Peña',    'ricardo.pena@gimnasio.example',    'Boxeo',                   false);

-- ---------------------------------------------------------------------------
-- Socios (ficticios). Ana, Bruno y Carla son los ids 1, 2 y 3.
-- ---------------------------------------------------------------------------
INSERT INTO socios (documento, nombres, apellidos, email, telefono, fecha_nacimiento, fecha_registro, activo)
SELECT v.documento, v.nombres, v.apellidos, v.email, v.telefono, v.nacimiento,
       now() - make_interval(days => v.registro_hace), v.activo
  FROM (VALUES
    ('52100001', 'Ana',      'Gómez',    'ana.gomez@correo.example',       '3005550001', DATE '1994-03-12', 131, true),
    ('80100002', 'Bruno',    'Díaz',     'bruno.diaz@correo.example',      '3005550002', DATE '1988-07-25', 177, true),
    ('52100003', 'Carla',    'Ruiz',     'carla.ruiz@correo.example',      '3005550003', DATE '1999-11-02', 121, true),
    ('80100004', 'Diego',    'Pardo',    'diego.pardo@correo.example',     '3005550004', DATE '1985-01-30', 201, true),
    ('52100005', 'Elena',    'Vargas',   'elena.vargas@correo.example',    '3005550005', DATE '1992-05-18',  61, true),
    ('80100006', 'Felipe',   'Moreno',   'felipe.moreno@correo.example',   NULL,         DATE '1979-09-09', 151, true),
    ('52100007', 'Gabriela', 'Rincón',   'gabriela.rincon@correo.example', '3005550007', DATE '2001-12-21',  51, true),
    ('80100008', 'Hugo',     'Salazar',  'hugo.salazar@correo.example',    '3005550008', NULL,               36, true),
    ('52100009', 'Isabel',   'Cárdenas', 'isabel.cardenas@correo.example', '3005550009', DATE '1990-04-04',  58, true),
    ('80100010', 'Julián',   'Torres',   'julian.torres@correo.example',   '3005550010', DATE '1983-08-14',  31, true),
    ('52100011', 'Karen',    'Mejía',    'karen.mejia@correo.example',     '3005550011', DATE '1996-02-27', 161, false), -- baja lógica
    ('80100012', 'Luis',     'Navarro',  'luis.navarro@correo.example',    '3005550012', DATE '1975-06-06', 111, true),
    ('52100013', 'Mariana',  'López',    'mariana.lopez@correo.example',   '3005550013', DATE '1997-10-10',  81, true),
    ('80100014', 'Nicolás',  'Prieto',   'nicolas.prieto@correo.example',  '3005550014', DATE '1991-03-03',  73, true),
    ('80100015', 'Óscar',    'Benítez',  'oscar.benitez@correo.example',   '3045550015', DATE '1980-12-01', 301, true),
    ('52100016', 'Paula',    'Quintero', 'paula.quintero@correo.example',  '3045550016', DATE '1995-07-07',  59, true),
    ('52100017', 'Rosa',     'Jiménez',  'rosa.jimenez@correo.example',    '3045550017', DATE '1987-09-19', 101, true),
    ('80100018', 'Santiago', 'Gil',      'santiago.gil@correo.example',    '3045550018', DATE '2000-01-15',   6, true),
    ('52100019', 'Tatiana',  'Suárez',   'tatiana.suarez@correo.example',  '3045550019', DATE '1993-11-11',  21, true),
    ('52100020', 'Daniela',  'Ospina',   'daniela.ospina@correo.example',  '3045550020', DATE '1998-04-22',  64, true)
  ) AS v(documento, nombres, apellidos, email, telefono, nacimiento, registro_hace, activo)
 ORDER BY CASE v.documento WHEN '52100001' THEN 1 WHEN '80100002' THEN 2
                           WHEN '52100003' THEN 3 ELSE 4 END,
          v.nombres;  -- Ana=1, Bruno=2, Carla=3, luego alfabético

-- ---------------------------------------------------------------------------
-- Usuarios de demostración (tabla 7.5). admin=1, recepcion=2, ana=3, bruno=4, carla=5.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_id    INTEGER;
    v_ana   INTEGER := (SELECT id_socio FROM socios WHERE documento = '52100001');
    v_bruno INTEGER := (SELECT id_socio FROM socios WHERE documento = '80100002');
    v_carla INTEGER := (SELECT id_socio FROM socios WHERE documento = '52100003');
BEGIN
    -- En PL/pgSQL, el argumento OUT de un CALL debe ser una variable.
    CALL sp_crear_usuario('admin',     'admin123',     'admin',     NULL,    v_id);
    CALL sp_crear_usuario('recepcion', 'recepcion123', 'recepcion', NULL,    v_id);
    CALL sp_crear_usuario('ana',       'ana12345',     'cliente',   v_ana,   v_id);
    CALL sp_crear_usuario('bruno',     'bruno123',     'cliente',   v_bruno, v_id);
    CALL sp_crear_usuario('carla',     'carla123',     'cliente',   v_carla, v_id);
END
$$;

-- ---------------------------------------------------------------------------
-- Membresías históricas. Desplazamientos en días respecto a hoy.
-- Primero las compradas ANTES de la subida de precio (compra < -50).
-- El trigger fija precio_acordado y fecha_fin con el plan vigente al insertar.
-- ---------------------------------------------------------------------------
INSERT INTO membresias (id_socio, id_plan, fecha_inicio, fecha_compra)
SELECT s.id_socio, p.id_plan, h.hoy + v.inicio,
       ((h.hoy + v.compra) + TIME '09:30') AT TIME ZONE 'America/Bogota'
  FROM (VALUES
    ('52100001', 'Mensual',    -130, -130), ('52100001', 'Mensual', -100, -100), ('52100001', 'Mensual', -70, -70),
    ('80100002', 'Trimestral', -176, -176), ('80100002', 'Mensual',  -86,  -86), ('80100002', 'Mensual', -56, -56),
    ('52100003', 'Mensual',    -120, -120), ('52100003', 'Mensual',  -75,  -75),
    ('80100004', 'Anual',      -200, -200),
    ('52100005', 'Trimestral',  -60,  -60),
    ('80100006', 'Mensual',    -150, -150), ('80100006', 'Mensual',  -90,  -90),
    ('52100009', 'Mensual',     -57,  -57),
    ('52100011', 'Mensual',    -160, -160),
    ('80100012', 'Mensual',    -110, -110),
    ('52100013', 'Trimestral',  -80,  -80),
    ('80100014', 'Mensual',     -72,  -72),
    ('80100015', 'Anual',      -300, -300),
    ('52100016', 'Mensual',     -58,  -58),
    ('52100017', 'Trimestral', -100, -100),
    ('52100020', 'Mensual',     -63,  -63)
  ) AS v(documento, plan, inicio, compra)
  JOIN socios s ON s.documento = v.documento
  JOIN planes p ON p.nombre = v.plan
 CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
 ORDER BY v.compra, v.documento;

-- Subida de precio del plan Mensual (hace 50 días en la historia). Las membresías
-- anteriores conservan 120.000 (R01).
UPDATE planes SET precio = 135000.00 WHERE nombre = 'Mensual';

INSERT INTO membresias (id_socio, id_plan, fecha_inicio, fecha_compra)
SELECT s.id_socio, p.id_plan, h.hoy + v.inicio,
       ((h.hoy + v.compra) + TIME '09:30') AT TIME ZONE 'America/Bogota'
  FROM (VALUES
    ('52100001', 'Mensual',    -40, -40), ('52100001', 'Mensual', -10, -10),   -- Ana: vigente hasta hoy+19
    ('80100002', 'Mensual',    -26, -26),                                      -- Bruno: vence hoy+3
    ('52100003', 'Mensual',    -45, -45),                                      -- Carla: venció hoy-16
    ('52100007', 'Mensual',    -50, -50), ('52100007', 'Mensual', -20, -20),
    ('80100008', 'Mensual',    -35, -35), ('80100008', 'Trimestral', 5, -1),   -- Hugo: hueco y luego futura
    ('52100009', 'Mensual',    -27, -27),
    ('80100010', 'Trimestral', -30, -30),                                      -- Julián: se cancela abajo
    ('80100012', 'Mensual',    -15, -15),                                      -- Luis: vigente sin asistencias
    ('80100014', 'Mensual',    -42, -42), ('80100014', 'Mensual', -12, -12),
    ('52100016', 'Mensual',    -28, -28),                                      -- Paula: vence hoy+1
    ('80100018', 'Mensual',     -5,  -5),
    ('52100019', 'Trimestral', -20, -20),
    ('52100020', 'Mensual',    -33, -33)
  ) AS v(documento, plan, inicio, compra)
  JOIN socios s ON s.documento = v.documento
  JOIN planes p ON p.nombre = v.plan
 CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
 ORDER BY v.compra, v.documento;

-- Julián cambió de plan: se cancela su Trimestral y compra un Anual que se
-- cruza con él (permitido porque la exclusión ignora las canceladas).
UPDATE membresias m
   SET estado = 'cancelada'
  FROM socios s, planes p
 WHERE s.id_socio = m.id_socio AND p.id_plan = m.id_plan
   AND s.documento = '80100010' AND p.nombre = 'Trimestral';

INSERT INTO membresias (id_socio, id_plan, fecha_inicio, fecha_compra)
SELECT s.id_socio, p.id_plan, h.hoy - 27, ((h.hoy - 27) + TIME '11:00') AT TIME ZONE 'America/Bogota'
  FROM socios s, planes p, (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
 WHERE s.documento = '80100010' AND p.nombre = 'Anual';

-- ---------------------------------------------------------------------------
-- Pagos del histórico: uno por membresía, por exactamente precio_acordado.
-- Compras de hace más de 90 días: migradas sin usuario que cobró (NULL).
-- Las recientes: cobradas por "recepcion" (y algunas por "admin").
-- ---------------------------------------------------------------------------
INSERT INTO pagos (id_membresia, id_usuario_registro, monto, metodo, referencia, fecha_pago)
SELECT m.id_membresia,
       CASE WHEN (m.fecha_compra AT TIME ZONE 'America/Bogota')::date < h.hoy - 90 THEN NULL
            WHEN m.id_membresia % 4 = 0 THEN ua.id_usuario
            ELSE ur.id_usuario
       END,
       m.precio_acordado,
       (ARRAY['efectivo', 'tarjeta', 'transferencia'])[1 + m.id_membresia % 3],
       CASE WHEN m.id_membresia % 3 = 0 THEN NULL
            ELSE 'REF-' || to_char(m.fecha_compra AT TIME ZONE 'America/Bogota', 'YYYYMMDD')
                        || '-' || lpad(m.id_membresia::text, 5, '0')
       END,
       m.fecha_compra + INTERVAL '5 minutes'
  FROM membresias m
 CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
  JOIN usuarios ua ON ua.login = 'admin'
  JOIN usuarios ur ON ur.login = 'recepcion'
 ORDER BY m.id_membresia;

-- ---------------------------------------------------------------------------
-- Clases: horario fijo diario desde hace 35 días hasta dentro de 7 días.
-- Sin choques de instructor por construcción (R09).
-- Mañana: Spinning Norte con cupo 3 y Funcional Norte con cupo 4 (demostración).
-- ---------------------------------------------------------------------------
INSERT INTO clases (id_actividad, id_sede, id_instructor, inicio, fin, cupo_maximo)
SELECT a.id_actividad, se.id_sede, i.id_instructor,
       ((h.hoy + d.dia) + hr.hora) AT TIME ZONE 'America/Bogota',
       ((h.hoy + d.dia) + hr.hora + INTERVAL '1 hour') AT TIME ZONE 'America/Bogota',
       CASE WHEN d.dia = 1 AND hr.sede = 'Sede Norte' AND hr.actividad = 'Spinning'  THEN 3
            WHEN d.dia = 1 AND hr.sede = 'Sede Norte' AND hr.actividad = 'Funcional' THEN 4
            ELSE hr.cupo
       END
  FROM (VALUES
    ('Sede Norte',     'Spinning',  '1010101010', TIME '07:00',  8),
    ('Sede Norte',     'Yoga',      '1020202020', TIME '18:00', 10),
    ('Sede Norte',     'Funcional', '1010101010', TIME '19:00', 12),
    ('Sede Chapinero', 'Pilates',   '1030303030', TIME '08:00',  6),
    ('Sede Chapinero', 'Funcional', '1040404040', TIME '18:00', 10),
    ('Sede Chapinero', 'Zumba',     '1030303030', TIME '19:00', 15),
    ('Sede Laureles',  'Yoga',      '1050505050', TIME '07:00',  8),
    ('Sede Laureles',  'Spinning',  '1050505050', TIME '18:00',  8)
  ) AS hr(sede, actividad, instructor, hora, cupo)
  JOIN sedes        se ON se.nombre    = hr.sede
  JOIN actividades  a  ON a.nombre     = hr.actividad
  JOIN instructores i  ON i.documento  = hr.instructor
 CROSS JOIN generate_series(-35, 7) AS d(dia)
 CROSS JOIN (SELECT (now() AT TIME ZONE 'America/Bogota')::date AS hoy) h
 ORDER BY d.dia, hr.hora, hr.sede;

-- Una clase pasada cancelada (hace 9 días): Pilates de Chapinero.
UPDATE clases c
   SET estado = 'cancelada', motivo_cancelacion = 'Instructora incapacitada'
  FROM sedes se, actividades a
 WHERE se.id_sede = c.id_sede AND a.id_actividad = c.id_actividad
   AND se.nombre = 'Sede Chapinero' AND a.nombre = 'Pilates'
   AND (c.inicio AT TIME ZONE 'America/Bogota')::date = (now() AT TIME ZONE 'America/Bogota')::date - 9;

-- ---------------------------------------------------------------------------
-- Reservas HISTÓRICAS (clases que ya iniciaron). D11: se desactiva
-- trg_reservas_validar solo en esta sección, porque el trigger (correctamente)
-- rechaza reservar clases pasadas y marcar estados finales al crear.
-- Coherencia que el seed garantiza a mano:
--   * solo socios con membresía vigente en la fecha de la clase (R12);
--   * cada socio reserva solo en su sede habitual, cuyas clases no se cruzan (R15);
--   * nunca más reservas que cupo (R10);
--   * clase cancelada => todas sus reservas canceladas.
-- La selección es determinista (hashtext), así que cada carga da el mismo patrón.
-- ---------------------------------------------------------------------------
ALTER TABLE reservas DISABLE TRIGGER trg_reservas_validar;

WITH perfil(documento, sede, propension, tasa_falta) AS (VALUES
    -- propension: % de clases de su sede que reserva; tasa_falta: % de no asistencias
    ('52100001', 'Sede Norte',     35,  5),
    ('80100002', 'Sede Norte',     40, 10),
    ('52100003', 'Sede Norte',     30, 10),
    ('80100004', 'Sede Norte',     45,  5),
    ('52100005', 'Sede Norte',     40,  8),
    ('80100006', 'Sede Norte',     30, 10),
    ('52100007', 'Sede Norte',     40, 45),   -- Gabriela falta mucho
    ('80100008', 'Sede Norte',     30, 15),
    ('52100009', 'Sede Chapinero', 45, 10),
    ('80100010', 'Sede Chapinero',  8, 20),
    ('52100011', 'Sede Chapinero', 30, 10),
    ('80100012', 'Sede Chapinero',  0,  0),   -- Luis paga y no viene (riesgo de abandono)
    ('52100013', 'Sede Chapinero', 45,  5),
    ('80100014', 'Sede Chapinero', 40, 25),
    ('80100015', 'Sede Laureles',  45,  5),
    ('52100016', 'Sede Laureles',  40, 30),
    ('52100017', 'Sede Laureles',  35, 10),
    ('80100018', 'Sede Laureles',  40,  5),
    ('52100019', 'Sede Laureles',  45, 10),
    ('52100020', 'Sede Laureles',  35, 15)
),
candidatas AS (
    SELECT c.id_clase, c.inicio, c.cupo_maximo, c.estado AS estado_clase,
           s.id_socio, pf.tasa_falta,
           pf.propension + CASE a.nombre WHEN 'Spinning'  THEN 25
                                         WHEN 'Pilates'   THEN 15
                                         WHEN 'Funcional' THEN 10
                                         WHEN 'Zumba'     THEN  5
                                         ELSE 0 END AS probabilidad,
           abs(hashtext(s.id_socio || ':' || c.id_clase)) % 100        AS dado_reserva,
           abs(hashtext(c.id_clase || ':' || s.id_socio || ':e')) % 100 AS dado_estado
      FROM clases c
      JOIN sedes se       ON se.id_sede = c.id_sede
      JOIN actividades a  ON a.id_actividad = c.id_actividad
      JOIN perfil pf      ON pf.sede = se.nombre
      JOIN socios s       ON s.documento = pf.documento
     WHERE c.inicio < now()
       AND pf.propension > 0
       AND fn_membresia_vigente(s.id_socio, (c.inicio AT TIME ZONE 'America/Bogota')::date) IS NOT NULL
),
elegidas AS (
    SELECT cd.*,
           row_number() OVER (PARTITION BY cd.id_clase ORDER BY cd.dado_reserva, cd.id_socio) AS orden
      FROM candidatas cd
     WHERE cd.dado_reserva < cd.probabilidad
)
INSERT INTO reservas (id_socio, id_clase, estado, fecha_reserva, fecha_cancelacion)
SELECT e.id_socio, e.id_clase,
       CASE WHEN e.estado_clase = 'cancelada' OR e.dado_estado < 8 THEN 'cancelada'
            WHEN e.dado_estado < 8 + e.tasa_falta                 THEN 'no_asistio'
            ELSE 'asistio'
       END,
       e.inicio - INTERVAL '1 day' + make_interval(mins => e.dado_reserva),
       CASE WHEN e.estado_clase = 'cancelada' OR e.dado_estado < 8
            THEN e.inicio - INTERVAL '3 hours' END
  FROM elegidas e
 WHERE e.orden <= e.cupo_maximo
 ORDER BY e.inicio, e.id_socio;

ALTER TABLE reservas ENABLE TRIGGER trg_reservas_validar;

-- ---------------------------------------------------------------------------
-- Reservas FUTURAS: pasan por trg_reservas_validar (cupo, vigencia, cruces),
-- así que el seed también prueba que los datos cumplen las reglas.
-- (sede, actividad, día relativo) identifica una única clase del horario.
-- ---------------------------------------------------------------------------
INSERT INTO reservas (id_socio, id_clase)
SELECT s.id_socio, c.id_clase
  FROM (VALUES
    -- Mañana, Sede Norte
    ('80100004', 'Sede Norte',     'Spinning',  1),   -- Diego  } Spinning: 2 de 3
    ('52100005', 'Sede Norte',     'Spinning',  1),   -- Elena  }
    ('80100004', 'Sede Norte',     'Funcional', 1),   -- Diego  }
    ('52100005', 'Sede Norte',     'Funcional', 1),   -- Elena  } Funcional: 3 de 4
    ('52100007', 'Sede Norte',     'Funcional', 1),   -- Gabriela }
    ('52100007', 'Sede Norte',     'Yoga',      1),   -- Gabriela } Yoga: 2 de 10
    ('52100013', 'Sede Norte',     'Yoga',      1),   -- Mariana  }
    ('52100016', 'Sede Laureles',  'Yoga',      1),   -- Paula (vence hoy+1)
    -- Próximos días
    ('80100002', 'Sede Norte',     'Yoga',      2),   -- Bruno (vence hoy+3)
    ('52100013', 'Sede Chapinero', 'Pilates',   2),
    ('80100014', 'Sede Chapinero', 'Pilates',   2),
    ('52100009', 'Sede Chapinero', 'Zumba',     2),   -- Isabel (vence hoy+2)
    ('80100012', 'Sede Chapinero', 'Funcional', 2),   -- Luis reserva pero aún no asiste
    ('80100015', 'Sede Laureles',  'Spinning',  3),
    ('52100019', 'Sede Laureles',  'Spinning',  3),
    ('80100018', 'Sede Laureles',  'Spinning',  3),
    ('52100001', 'Sede Norte',     'Yoga',      4),   -- Ana tiene otra reserva, no en el Spinning de mañana
    ('80100004', 'Sede Norte',     'Spinning',  5),
    ('52100005', 'Sede Norte',     'Spinning',  5),
    ('80100010', 'Sede Chapinero', 'Zumba',     6)
  ) AS v(documento, sede, actividad, dia)
  JOIN socios s       ON s.documento = v.documento
  JOIN sedes se       ON se.nombre = v.sede
  JOIN actividades a  ON a.nombre = v.actividad
  JOIN clases c       ON c.id_sede = se.id_sede
                     AND c.id_actividad = a.id_actividad
                     AND (c.inicio AT TIME ZONE 'America/Bogota')::date
                         = (now() AT TIME ZONE 'America/Bogota')::date + v.dia
 ORDER BY v.dia, v.sede, v.actividad, v.documento;

-- ---------------------------------------------------------------------------
-- Verificación de las precondiciones de la demostración. Si algo no cuadra,
-- la carga falla aquí (ON_ERROR_STOP) en lugar de dejar una demo rota.
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_hoy   DATE := (now() AT TIME ZONE 'America/Bogota')::date;
    v_n     INTEGER;
    v_cupo  INTEGER;
    v_est   TEXT;
BEGIN
    SELECT cupo_maximo, reservas_activas INTO v_cupo, v_n
      FROM vw_ocupacion_clases
     WHERE actividad = 'Spinning' AND sede = 'Sede Norte'
       AND (inicio AT TIME ZONE 'America/Bogota')::date = v_hoy + 1;
    IF v_cupo IS DISTINCT FROM 3 OR v_n IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION 'Seed: Spinning de mañana debería tener cupo 3 y 2 reservas (tiene % y %)', v_cupo, v_n;
    END IF;

    SELECT estado_calculado INTO v_est FROM vw_membresias_estado
     WHERE documento = '52100001' AND estado_calculado IN ('vigente', 'por_vencer');
    IF v_est IS DISTINCT FROM 'vigente' THEN
        RAISE EXCEPTION 'Seed: Ana debería estar vigente (está %)', v_est;
    END IF;

    SELECT estado_calculado INTO v_est FROM vw_membresias_estado
     WHERE documento = '80100002' AND estado_calculado IN ('vigente', 'por_vencer');
    IF v_est IS DISTINCT FROM 'por_vencer' THEN
        RAISE EXCEPTION 'Seed: Bruno debería estar por vencer (está %)', v_est;
    END IF;

    IF fn_membresia_vigente((SELECT id_socio FROM socios WHERE documento = '52100003')) IS NOT NULL THEN
        RAISE EXCEPTION 'Seed: Carla no debería tener membresía vigente';
    END IF;

    SELECT count(*) INTO v_n FROM membresias m JOIN planes p USING (id_plan)
     WHERE p.nombre = 'Mensual' AND m.precio_acordado = 120000;
    IF v_n = 0 THEN
        RAISE EXCEPTION 'Seed: faltan membresías Mensual antiguas a 120.000';
    END IF;

    -- Ninguna clase excede su cupo, tampoco en el histórico.
    IF EXISTS (SELECT 1 FROM vw_ocupacion_clases WHERE reservas_activas > cupo_maximo) THEN
        RAISE EXCEPTION 'Seed: hay clases con más reservas que cupo';
    END IF;
END
$$;

COMMIT;

RESET ROLE;
