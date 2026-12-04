-- =============================================================================
-- 07_security.sql  -  GRANT / REVOKE y Row Level Security (modelo sección 7)
-- Ejecuta: superusuario, que asume gym_owner (el dueño concede sobre sus objetos).
-- Orden: 8 de 9.
--
-- Principios:
--  * gym_api no tiene privilegios sobre tablas (R23): solo CONNECT, USAGE y
--    EXECUTE sobre fn_autenticar. Todo lo demás exige SET LOCAL ROLE.
--  * EXECUTE revocado a PUBLIC en todas las rutinas de gym_owner; se concede rol a rol.
--  * RLS habilitado (sin FORCE) en socios, membresias, pagos y reservas: el dueño
--    no está sujeto a RLS, que es lo que necesitan las funciones DEFINER.
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- 1. Limpieza: nada para PUBLIC.
-- ---------------------------------------------------------------------------
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT p.oid::regprocedure AS firma,
               CASE p.prokind WHEN 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END AS tipo
          FROM pg_proc p
         WHERE p.pronamespace = 'public'::regnamespace
           AND p.proowner = 'gym_owner'::regrole
    LOOP
        EXECUTE format('REVOKE ALL ON %s %s FROM PUBLIC', r.tipo, r.firma);
    END LOOP;
END
$$;

-- ---------------------------------------------------------------------------
-- 2. Privilegios sobre tablas (7.3). S=SELECT I=INSERT U=UPDATE D=DELETE.
-- ---------------------------------------------------------------------------
-- Catálogos: admin SIUD; recepción y cliente solo lectura.
GRANT SELECT, INSERT, UPDATE, DELETE ON sedes, actividades, planes, clases TO gym_admin;
GRANT SELECT ON sedes, actividades, planes, clases TO gym_recepcion, gym_cliente;

-- Instructores: el cliente no los lee directamente (ve el nombre por la vista).
GRANT SELECT, INSERT, UPDATE, DELETE ON instructores TO gym_admin;
GRANT SELECT ON instructores TO gym_recepcion;

-- Socios: recepción registra y edita, pero no borra. Cliente: solo su fila (RLS).
GRANT SELECT, INSERT, UPDATE, DELETE ON socios TO gym_admin;
GRANT SELECT, INSERT, UPDATE ON socios TO gym_recepcion;
GRANT SELECT ON socios TO gym_cliente;

-- Usuarios: solo admin; nunca password_hash. Altas solo por sp_crear_usuario.
GRANT SELECT (id_usuario, login, rol, id_socio, activo, fecha_creacion) ON usuarios TO gym_admin;
GRANT UPDATE (activo) ON usuarios TO gym_admin;

-- Membresías y pagos: lectura (RLS filtra al cliente). El dinero entra solo por
-- sp_vender_membresia (R26). admin necesita UPDATE(estado) porque
-- sp_cancelar_membresia es INVOKER; el trigger impide tocar lo demás.
GRANT SELECT ON membresias, pagos TO gym_admin, gym_recepcion, gym_cliente;
GRANT UPDATE (estado) ON membresias TO gym_admin;

-- Reservas: crear (solo id_socio, id_clase) y cambiar estado. RLS y el trigger
-- deciden qué filas y qué transiciones.
GRANT SELECT ON reservas TO gym_admin, gym_recepcion, gym_cliente;
GRANT INSERT (id_socio, id_clase) ON reservas TO gym_admin, gym_recepcion, gym_cliente;
GRANT UPDATE (estado) ON reservas TO gym_admin, gym_recepcion, gym_cliente;

-- Vistas
GRANT SELECT ON vw_ocupacion_clases, vw_membresias_estado TO gym_admin, gym_recepcion, gym_cliente;

-- ---------------------------------------------------------------------------
-- 3. Rutinas
-- ---------------------------------------------------------------------------
GRANT EXECUTE ON FUNCTION fn_id_socio_sesion(), fn_id_usuario_sesion(),
                          fn_membresia_vigente(INTEGER, DATE), fn_cupos_disponibles(INTEGER)
      TO gym_admin, gym_recepcion, gym_cliente;

GRANT EXECUTE ON PROCEDURE sp_reservar_clase(INTEGER, INTEGER, INTEGER)
      TO gym_admin, gym_recepcion, gym_cliente;

GRANT EXECUTE ON PROCEDURE sp_vender_membresia(INTEGER, INTEGER, VARCHAR, VARCHAR, DATE, INTEGER)
      TO gym_admin, gym_recepcion;

GRANT EXECUTE ON PROCEDURE sp_cancelar_clase(INTEGER, VARCHAR, INTEGER),
                           sp_cancelar_membresia(INTEGER, INTEGER),
                           sp_crear_usuario(VARCHAR, TEXT, VARCHAR, INTEGER, INTEGER)
      TO gym_admin;

-- Solo el usuario de conexión, antes de asumir un rol (aún no hay sesión).
GRANT EXECUTE ON FUNCTION fn_autenticar(VARCHAR, TEXT) TO gym_api;
GRANT EXECUTE ON PROCEDURE sp_registrar_cliente(VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, INTEGER, INTEGER)
      TO gym_api;

-- ---------------------------------------------------------------------------
-- 4. Row Level Security (7.4). Políticas permisivas. Si app.id_socio no está
--    definido, fn_id_socio_sesion() es NULL y el cliente no ve nada (R23).
-- ---------------------------------------------------------------------------
ALTER TABLE socios     ENABLE ROW LEVEL SECURITY;
ALTER TABLE membresias ENABLE ROW LEVEL SECURITY;
ALTER TABLE pagos      ENABLE ROW LEVEL SECURITY;
ALTER TABLE reservas   ENABLE ROW LEVEL SECURITY;

-- socios
CREATE POLICY pol_socios_personal ON socios
    FOR ALL TO gym_admin, gym_recepcion
    USING (true) WITH CHECK (true);
CREATE POLICY pol_socios_cliente ON socios
    FOR SELECT TO gym_cliente
    USING (id_socio = fn_id_socio_sesion());

-- membresias
CREATE POLICY pol_membresias_personal ON membresias
    FOR ALL TO gym_admin, gym_recepcion
    USING (true) WITH CHECK (true);
CREATE POLICY pol_membresias_cliente ON membresias
    FOR SELECT TO gym_cliente
    USING (id_socio = fn_id_socio_sesion());

-- pagos
CREATE POLICY pol_pagos_personal ON pagos
    FOR SELECT TO gym_admin, gym_recepcion
    USING (true);
CREATE POLICY pol_pagos_cliente ON pagos
    FOR SELECT TO gym_cliente
    USING (EXISTS (SELECT 1
                     FROM membresias m
                    WHERE m.id_membresia = pagos.id_membresia
                      AND m.id_socio = fn_id_socio_sesion()));

-- reservas
CREATE POLICY pol_reservas_personal ON reservas
    FOR ALL TO gym_admin, gym_recepcion
    USING (true) WITH CHECK (true);
CREATE POLICY pol_reservas_cliente_ver ON reservas
    FOR SELECT TO gym_cliente
    USING (id_socio = fn_id_socio_sesion());
CREATE POLICY pol_reservas_cliente_crear ON reservas
    FOR INSERT TO gym_cliente
    WITH CHECK (id_socio = fn_id_socio_sesion());
CREATE POLICY pol_reservas_cliente_cancelar ON reservas
    FOR UPDATE TO gym_cliente
    USING (id_socio = fn_id_socio_sesion())
    WITH CHECK (id_socio = fn_id_socio_sesion() AND estado = 'cancelada');

RESET ROLE;
