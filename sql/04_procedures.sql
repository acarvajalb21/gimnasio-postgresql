-- =============================================================================
-- 04_procedures.sql  -  Procedimientos almacenados (modelo 6.2)
-- Ejecuta: superusuario, que asume gym_owner. Orden: 5 de 9.
--
--   sp_vender_membresia    (requisito)  venta + pago atómicos; única entrada de dinero (R04-R06, R26)
--   sp_reservar_clase      (requisito)  punto de entrada único para reservar (R10-R16, R25)
--   sp_cancelar_clase                   cancela la clase y libera sus reservas (R18)
--   sp_cancelar_membresia               cancela y libera reservas no cubiertas (R08, D4)
--   sp_crear_usuario                    alta de usuarios con hash bcrypt (R22)
--
-- Política transaccional (D8): sin COMMIT interno. Un CALL es atómico: si
-- cualquier paso falla, la transacción de la petición se revierte completa.
--
-- Concurrencia: los bloqueos se toman siempre en el mismo orden para evitar
-- interbloqueos:  clases -> socios  (reserva)   y   membresias -> socios
-- (cancelación de membresía). La venta solo bloquea socios.
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- sp_vender_membresia
-- Pasos: validar sesión, socio y plan (GY005/GY006); resolver fecha de inicio;
-- insertar membresía (el trigger fija precio_acordado y fecha_fin); insertar el
-- pago por exactamente precio_acordado, registrado a nombre de app.id_usuario.
-- p_fecha_inicio NULL => día siguiente al fin de la última membresía activa que
-- aún no ha vencido; si no hay, hoy (America/Bogota) (R04).
-- Concurrencia: bloquea la fila del socio (FOR NO KEY UPDATE), así dos ventas
-- simultáneas al mismo socio se serializan y la segunda calcula su inicio
-- después de ver la primera (quedan consecutivas, no se cruzan).
-- SECURITY DEFINER: recepción cobra sin tener INSERT directo sobre membresias/pagos.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_vender_membresia(
    p_id_socio      INTEGER,
    p_id_plan       INTEGER,
    p_metodo_pago   VARCHAR,
    p_referencia    VARCHAR,
    p_fecha_inicio  DATE,
    OUT p_id_membresia INTEGER
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_hoy           DATE := (now() AT TIME ZONE 'America/Bogota')::date;
    v_id_usuario    INTEGER := fn_id_usuario_sesion();
    v_socio_activo  BOOLEAN;
    v_plan_activo   BOOLEAN;
    v_inicio        DATE;
    v_precio        NUMERIC(12,2);
BEGIN
    -- Trazabilidad de caja (D19): todo pago nuevo registra quién cobró.
    IF v_id_usuario IS NULL THEN
        RAISE EXCEPTION 'La sesión no identifica al usuario que cobra (app.id_usuario)'
              USING ERRCODE = '42501';
    END IF;

    SELECT s.activo INTO v_socio_activo
      FROM socios s
     WHERE s.id_socio = p_id_socio
       FOR NO KEY UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El socio % no existe', p_id_socio USING ERRCODE = 'GY005';
    END IF;

    SELECT p.activo INTO v_plan_activo
      FROM planes p
     WHERE p.id_plan = p_id_plan;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'El plan % no existe', p_id_plan USING ERRCODE = 'GY005';
    END IF;

    IF NOT v_socio_activo THEN
        RAISE EXCEPTION 'El socio % está inactivo', p_id_socio USING ERRCODE = 'GY006';
    END IF;
    IF NOT v_plan_activo THEN
        RAISE EXCEPTION 'El plan % está inactivo y no se puede vender', p_id_plan USING ERRCODE = 'GY006';
    END IF;

    v_inicio := p_fecha_inicio;
    IF v_inicio IS NULL THEN
        SELECT max(m.fecha_fin) + 1 INTO v_inicio
          FROM membresias m
         WHERE m.id_socio = p_id_socio
           AND m.estado = 'activa'
           AND m.fecha_fin >= v_hoy;
        v_inicio := COALESCE(v_inicio, v_hoy);
    END IF;

    -- precio_acordado y fecha_fin los fija trg_membresias_condiciones (R01, R02).
    INSERT INTO membresias (id_socio, id_plan, fecha_inicio)
    VALUES (p_id_socio, p_id_plan, v_inicio)
    RETURNING id_membresia, precio_acordado INTO p_id_membresia, v_precio;

    -- R06: mismo CALL. Un método inválido (23514) o una referencia duplicada
    -- (23505) revierten también la membresía.
    INSERT INTO pagos (id_membresia, id_usuario_registro, monto, metodo, referencia)
    VALUES (p_id_membresia, v_id_usuario, v_precio, p_metodo_pago, NULLIF(btrim(p_referencia), ''));
END;
$$;
COMMENT ON PROCEDURE sp_vender_membresia(INTEGER, INTEGER, VARCHAR, VARCHAR, DATE, INTEGER) IS
    'Vende una membresía y registra su pago completo en una sola operación. Errores: 42501, GY005, GY006, 23P01, 23514, 23505.';

-- ---------------------------------------------------------------------------
-- sp_reservar_clase
-- SECURITY INVOKER: corre con el rol de la petición, así que RLS y los GRANT
-- siguen aplicando. Las reglas de cupo, vigencia y solapamiento las aplica
-- trg_reservas_validar (garantía aunque se salte este procedimiento).
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_reservar_clase(
    p_id_socio  INTEGER,
    p_id_clase  INTEGER,
    OUT p_id_reserva INTEGER
)
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
BEGIN
    -- R25: un cliente solo reserva para sí mismo.
    IF current_user = 'gym_cliente'
       AND (fn_id_socio_sesion() IS NULL OR p_id_socio IS DISTINCT FROM fn_id_socio_sesion()) THEN
        RAISE EXCEPTION 'Un cliente solo puede reservar para sí mismo'
              USING ERRCODE = 'GY008';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM socios s WHERE s.id_socio = p_id_socio) THEN
        RAISE EXCEPTION 'El socio % no existe', p_id_socio USING ERRCODE = 'GY005';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM clases c WHERE c.id_clase = p_id_clase) THEN
        RAISE EXCEPTION 'La clase % no existe', p_id_clase USING ERRCODE = 'GY005';
    END IF;

    INSERT INTO reservas (id_socio, id_clase)
    VALUES (p_id_socio, p_id_clase)
    RETURNING id_reserva INTO p_id_reserva;
END;
$$;
COMMENT ON PROCEDURE sp_reservar_clase(INTEGER, INTEGER, INTEGER) IS
    'Reserva un cupo. Errores: GY008, GY005 y los de trg_reservas_validar (GY001, GY002, GY003, GY004, GY006, 23505).';

-- ---------------------------------------------------------------------------
-- sp_cancelar_clase (R18)
-- Bloquea la clase (FOR UPDATE): una reserva concurrente espera y, al continuar,
-- ve la clase cancelada (GY003). Las reservas se cancelan en la misma transacción.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_cancelar_clase(
    p_id_clase INTEGER,
    p_motivo   VARCHAR,
    OUT p_reservas_canceladas INTEGER
)
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_estado VARCHAR(12);
    v_inicio TIMESTAMPTZ;
BEGIN
    SELECT c.estado, c.inicio INTO v_estado, v_inicio
      FROM clases c
     WHERE c.id_clase = p_id_clase
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'La clase % no existe', p_id_clase USING ERRCODE = 'GY005';
    END IF;

    IF v_estado <> 'programada' THEN
        RAISE EXCEPTION 'La clase % ya está cancelada', p_id_clase USING ERRCODE = 'GY003';
    END IF;
    IF v_inicio <= now() THEN
        RAISE EXCEPTION 'La clase % ya inició; no se puede cancelar', p_id_clase USING ERRCODE = 'GY003';
    END IF;

    IF p_motivo IS NULL OR btrim(p_motivo) = '' THEN
        RAISE EXCEPTION 'El motivo de cancelación es obligatorio' USING ERRCODE = '23514';
    END IF;

    UPDATE clases
       SET estado = 'cancelada',
           motivo_cancelacion = btrim(p_motivo)
     WHERE id_clase = p_id_clase;

    UPDATE reservas
       SET estado = 'cancelada'
     WHERE id_clase = p_id_clase
       AND estado = 'confirmada';
    GET DIAGNOSTICS p_reservas_canceladas = ROW_COUNT;
END;
$$;
COMMENT ON PROCEDURE sp_cancelar_clase(INTEGER, VARCHAR, INTEGER) IS
    'Cancela una clase programada futura y sus reservas confirmadas. Devuelve cuántas reservas canceló. Errores: GY005, GY003, 23514, 42501.';

-- ---------------------------------------------------------------------------
-- sp_cancelar_membresia (R08, D4)
-- Bloquea la membresía y luego el socio: una reserva concurrente del mismo socio
-- (que bloquea el socio en trg_reservas_validar) queda serializada, de modo que
-- o bien la reserva ya existe y se cancela aquí, o bien la reserva espera, ve la
-- membresía cancelada y falla con GY002.
-- Cancela solo las reservas confirmadas en clases programadas futuras cuya fecha
-- (America/Bogota) ya no queda cubierta por otra membresía vigente.
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_cancelar_membresia(
    p_id_membresia INTEGER,
    OUT p_reservas_canceladas INTEGER
)
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_id_socio INTEGER;
    v_estado   VARCHAR(10);
BEGIN
    SELECT m.id_socio, m.estado INTO v_id_socio, v_estado
      FROM membresias m
     WHERE m.id_membresia = p_id_membresia
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'La membresía % no existe', p_id_membresia USING ERRCODE = 'GY005';
    END IF;
    IF v_estado <> 'activa' THEN
        RAISE EXCEPTION 'La membresía % no está activa', p_id_membresia USING ERRCODE = 'GY003';
    END IF;

    PERFORM 1 FROM socios s WHERE s.id_socio = v_id_socio FOR NO KEY UPDATE;

    -- trg_membresias_condiciones asigna fecha_cancelacion.
    UPDATE membresias SET estado = 'cancelada' WHERE id_membresia = p_id_membresia;

    UPDATE reservas r
       SET estado = 'cancelada'
      FROM clases c
     WHERE c.id_clase = r.id_clase
       AND r.id_socio = v_id_socio
       AND r.estado = 'confirmada'
       AND c.estado = 'programada'
       AND c.inicio > now()
       AND fn_membresia_vigente(v_id_socio, (c.inicio AT TIME ZONE 'America/Bogota')::date) IS NULL;
    GET DIAGNOSTICS p_reservas_canceladas = ROW_COUNT;
END;
$$;
COMMENT ON PROCEDURE sp_cancelar_membresia(INTEGER, INTEGER) IS
    'Cancela una membresía activa y las reservas futuras que dejan de estar cubiertas. Errores: GY005, GY003, 42501.';

-- ---------------------------------------------------------------------------
-- sp_crear_usuario (R22)
-- El hash bcrypt se genera en la base (crypt + gen_salt('bf', 10)); nadie tiene
-- INSERT directo sobre usuarios ni puede leer password_hash.
-- Longitud de contraseña: 8 a 72 caracteres y además a lo sumo 72 bytes, que es
-- el límite real de bcrypt (con caracteres multibyte, 72 caracteres pueden
-- superar 72 bytes y bcrypt ignoraría el resto).
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_crear_usuario(
    p_login     VARCHAR,
    p_password  TEXT,
    p_rol       VARCHAR,
    p_id_socio  INTEGER,
    OUT p_id_usuario INTEGER
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF p_rol IS NULL OR p_rol NOT IN ('admin', 'recepcion', 'cliente') THEN
        RAISE EXCEPTION 'Rol inválido: %', p_rol USING ERRCODE = '23514';
    END IF;

    IF p_password IS NULL
       OR char_length(p_password) NOT BETWEEN 8 AND 72
       OR octet_length(p_password) > 72 THEN
        RAISE EXCEPTION 'La contraseña debe tener entre 8 y 72 caracteres (máximo 72 bytes)'
              USING ERRCODE = '23514';
    END IF;

    IF p_id_socio IS NOT NULL
       AND NOT EXISTS (SELECT 1 FROM socios s WHERE s.id_socio = p_id_socio) THEN
        RAISE EXCEPTION 'El socio % no existe', p_id_socio USING ERRCODE = 'GY005';
    END IF;

    -- ck_usuarios_rol_socio (23514), ck_usuarios_login (23514),
    -- uq_usuarios_login / uq_usuarios_socio (23505) completan la validación.
    INSERT INTO usuarios (login, password_hash, rol, id_socio)
    VALUES (btrim(p_login), crypt(p_password, gen_salt('bf', 10)), p_rol, p_id_socio)
    RETURNING id_usuario INTO p_id_usuario;
END;
$$;
COMMENT ON PROCEDURE sp_crear_usuario(VARCHAR, TEXT, VARCHAR, INTEGER, INTEGER) IS
    'Crea un usuario con contraseña bcrypt. Errores: 23514, 23505, GY005, 42501.';

-- ---------------------------------------------------------------------------
-- sp_registrar_cliente (R28): registro público desde la interfaz web.
-- Crea el socio y su usuario cliente en UNA transacción: si el login o la
-- contraseña no son válidos, o el documento/email/login ya existen, no queda
-- un socio huérfano. Reutiliza sp_crear_usuario (hash bcrypt en la base).
-- El socio nace sin membresía: para reservar debe pagar en recepción (R07).
-- Lo ejecuta gym_api SIN rol, como fn_autenticar (aún no hay sesión).
-- Errores: 23505 (uq_socios_documento, uq_socios_email, uq_usuarios_login),
--          23514 (email, login o contraseña con formato inválido, nombres vacíos).
-- ---------------------------------------------------------------------------
CREATE PROCEDURE sp_registrar_cliente(
    p_documento  VARCHAR,
    p_nombres    VARCHAR,
    p_apellidos  VARCHAR,
    p_email      VARCHAR,
    p_telefono   VARCHAR,
    p_login      VARCHAR,
    p_password   TEXT,
    OUT p_id_socio   INTEGER,
    OUT p_id_usuario INTEGER
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
BEGIN
    INSERT INTO socios (documento, nombres, apellidos, email, telefono)
    VALUES (btrim(p_documento), btrim(p_nombres), btrim(p_apellidos), btrim(p_email),
            NULLIF(btrim(p_telefono), ''))
    RETURNING id_socio INTO p_id_socio;

    CALL sp_crear_usuario(p_login, p_password, 'cliente', p_id_socio, p_id_usuario);
END;
$$;
COMMENT ON PROCEDURE sp_registrar_cliente(VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, VARCHAR, TEXT, INTEGER, INTEGER) IS
    'Registro público: socio + usuario cliente en una transacción. Errores: 23505, 23514.';

RESET ROLE;
