-- =============================================================================
-- 03_functions.sql  -  Funciones (modelo 6.1)
-- Ejecuta: superusuario, que asume gym_owner. Orden: 4 de 9.
--
--   fn_id_socio_sesion / fn_id_usuario_sesion   auxiliares de sesión (RLS, procedimientos)
--   fn_membresia_vigente   (requisito)  única definición de "vigente" (R07)
--   fn_cupos_disponibles   (requisito)  cupos libres de una clase con conteo global (R10)
--   fn_autenticar                       verificación bcrypt dentro de la base (R21)
--
-- Todo objeto SECURITY DEFINER: dueño gym_owner, SET search_path = public, pg_temp,
-- EXECUTE revocado a PUBLIC (07_security.sql) y concedido solo a quien corresponde.
-- Fecha de calendario "hoy" siempre en America/Bogota, sin depender de la sesión (R20).
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- Auxiliares de sesión. La API fija app.id_socio y app.id_usuario con
-- set_config(..., true) en cada transacción. Cadena vacía o ausente => NULL.
-- Son SQL simples sin SET para que el planificador pueda incrustarlas en RLS.
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_id_socio_sesion()
RETURNS INTEGER
LANGUAGE sql STABLE
AS $$
    SELECT NULLIF(current_setting('app.id_socio', true), '')::integer
$$;
COMMENT ON FUNCTION fn_id_socio_sesion() IS 'Socio de la sesión (app.id_socio) o NULL. Base de las políticas RLS del cliente.';

CREATE FUNCTION fn_id_usuario_sesion()
RETURNS INTEGER
LANGUAGE sql STABLE
AS $$
    SELECT NULLIF(current_setting('app.id_usuario', true), '')::integer
$$;
COMMENT ON FUNCTION fn_id_usuario_sesion() IS 'Usuario de la sesión (app.id_usuario) o NULL. Lo usa sp_vender_membresia para registrar quién cobró.';

-- ---------------------------------------------------------------------------
-- fn_membresia_vigente(p_id_socio, p_fecha) -> id_membresia vigente o NULL (R07).
-- Vigente en F  <=>  estado = 'activa' AND fecha_inicio <= F <= fecha_fin.
-- SECURITY INVOKER a propósito: un cliente que pregunta por otro socio recibe
-- NULL porque RLS oculta la fila; llamada desde un trigger DEFINER ve todo.
-- p_fecha por defecto: hoy en America/Bogota (R20), no CURRENT_DATE de la sesión.
-- La exclusión ex_membresias_sin_solape garantiza a lo sumo una fila.
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_membresia_vigente(
    p_id_socio INTEGER,
    p_fecha    DATE DEFAULT ((now() AT TIME ZONE 'America/Bogota')::date)
)
RETURNS INTEGER
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    SELECT m.id_membresia
      FROM membresias m
     WHERE m.id_socio = p_id_socio
       AND m.estado = 'activa'
       AND p_fecha BETWEEN m.fecha_inicio AND m.fecha_fin
     ORDER BY m.fecha_inicio DESC
     LIMIT 1
$$;
COMMENT ON FUNCTION fn_membresia_vigente(INTEGER, DATE) IS
    'R07. id_membresia vigente del socio en la fecha (por defecto hoy en America/Bogota) o NULL. No lanza errores.';

-- ---------------------------------------------------------------------------
-- fn_cupos_disponibles(p_id_clase) -> cupo_maximo - reservas que ocupan cupo;
-- 0 si la clase está cancelada. GY005 si la clase no existe.
-- SECURITY DEFINER: bajo RLS un cliente solo ve sus reservas y contaría mal.
-- Solo devuelve un número; no expone datos personales.
-- Ocupan cupo (R10): confirmada, asistio, no_asistio  =  estado <> 'cancelada'.
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_cupos_disponibles(p_id_clase INTEGER)
RETURNS INTEGER
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_cupo    INTEGER;
    v_estado  VARCHAR(12);
    v_ocupado INTEGER;
BEGIN
    SELECT c.cupo_maximo, c.estado
      INTO v_cupo, v_estado
      FROM clases c
     WHERE c.id_clase = p_id_clase;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'La clase % no existe', p_id_clase
              USING ERRCODE = 'GY005';
    END IF;

    IF v_estado = 'cancelada' THEN
        RETURN 0;
    END IF;

    SELECT count(*) INTO v_ocupado
      FROM reservas r
     WHERE r.id_clase = p_id_clase
       AND r.estado <> 'cancelada';

    RETURN GREATEST(v_cupo - v_ocupado, 0);
END;
$$;
COMMENT ON FUNCTION fn_cupos_disponibles(INTEGER) IS
    'Cupos libres de la clase con conteo global (todas las reservas); 0 si está cancelada. GY005 si no existe.';

-- ---------------------------------------------------------------------------
-- fn_autenticar(p_login, p_password) -> (id_usuario, rol, id_socio) o 0 filas.
-- La API no puede leer password_hash: la comparación bcrypt ocurre aquí.
-- Login sin distinguir mayúsculas. Cero filas ante cualquier fallo (login
-- inexistente, contraseña errónea, usuario inactivo, argumentos NULL), sin
-- decir cuál. Para un login inexistente compara contra un hash ficticio de
-- igual costo para que el tiempo de respuesta no revele si el login existe.
-- EXECUTE: solo gym_api (07_security.sql).
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_autenticar(p_login VARCHAR, p_password TEXT)
RETURNS TABLE (id_usuario INTEGER, rol VARCHAR, id_socio INTEGER)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
#variable_conflict use_column
DECLARE
    -- Hash bcrypt (costo 10) de un valor aleatorio descartado: solo iguala tiempos.
    c_hash_ficticio CONSTANT TEXT := '$2a$10$8.AyFKeEi2ienAsRpFqIj.hSJgUQxRhsW0gqXCYlMujTz01cp8rNO';
    v_usuario  usuarios%ROWTYPE;
    v_calculado TEXT;
BEGIN
    IF p_login IS NULL OR p_password IS NULL THEN
        PERFORM crypt('x', c_hash_ficticio);
        RETURN;
    END IF;

    SELECT u.* INTO v_usuario
      FROM usuarios u
     WHERE lower(u.login) = lower(p_login);

    IF NOT FOUND THEN
        PERFORM crypt(p_password, c_hash_ficticio);
        RETURN;
    END IF;

    -- Se calcula siempre el hash (también para inactivos) para no revelar el estado.
    v_calculado := crypt(p_password, v_usuario.password_hash);

    IF v_calculado = v_usuario.password_hash AND v_usuario.activo THEN
        id_usuario := v_usuario.id_usuario;
        rol        := v_usuario.rol;
        id_socio   := v_usuario.id_socio;
        RETURN NEXT;
    END IF;
    RETURN;
END;
$$;
COMMENT ON FUNCTION fn_autenticar(VARCHAR, TEXT) IS
    'R21. Devuelve (id_usuario, rol, id_socio) si las credenciales son válidas y el usuario está activo; 0 filas si no.';

RESET ROLE;
