-- =============================================================================
-- 06_triggers.sql  -  Triggers (modelo 6.4)
-- Ejecuta: superusuario, que asume gym_owner. Orden: 7 de 9.
--
--   trg_membresias_condiciones  (requisito)  precio y duración congelados (R01-R03)
--   trg_reservas_validar        (requisito)  guardián del cupo y del ciclo de vida (R10-R17)
--   trg_clases_validar_cupo     (D7)         el cupo no baja de lo ocupado (R11)
--   trg_clases_validar_recursos (añadido)    sede / instructor inactivos no reciben clases nuevas (4.1, 4.7)
--
-- Las funciones de trigger son VOLATILE (por defecto): en READ COMMITTED cada
-- sentencia interna toma una instantánea nueva, de modo que el COUNT posterior
-- al FOR UPDATE ve las reservas que confirmó quien tenía el bloqueo.
-- No usar REPEATABLE READ en las transacciones de la API.
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- trg_membresias_condiciones  -  BEFORE INSERT OR UPDATE ON membresias
-- INVOKER: en la práctica corre como gym_owner (desde sp_vender_membresia, que
-- es DEFINER) o como gym_admin (sp_cancelar_membresia, que solo cambia estado).
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_trg_membresias_condiciones()
RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_precio    NUMERIC(12,2);
    v_duracion  SMALLINT;
    v_activo    BOOLEAN;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT p.precio, p.duracion_dias, p.activo
          INTO v_precio, v_duracion, v_activo
          FROM planes p
         WHERE p.id_plan = NEW.id_plan;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'El plan % no existe', NEW.id_plan USING ERRCODE = 'GY005';
        END IF;
        IF NOT v_activo THEN
            RAISE EXCEPTION 'El plan % está inactivo y no se puede vender', NEW.id_plan USING ERRCODE = 'GY006';
        END IF;

        -- R01 y R02: se ignora cualquier valor enviado por el cliente.
        NEW.precio_acordado   := v_precio;
        NEW.fecha_fin         := NEW.fecha_inicio + v_duracion - 1;
        -- Una venta nace activa; la cancelación es una transición posterior.
        NEW.estado            := 'activa';
        NEW.fecha_cancelacion := NULL;
        RETURN NEW;
    END IF;

    -- UPDATE (R03)
    IF NEW.id_socio        IS DISTINCT FROM OLD.id_socio
       OR NEW.id_plan         IS DISTINCT FROM OLD.id_plan
       OR NEW.fecha_inicio    IS DISTINCT FROM OLD.fecha_inicio
       OR NEW.fecha_fin       IS DISTINCT FROM OLD.fecha_fin
       OR NEW.precio_acordado IS DISTINCT FROM OLD.precio_acordado THEN
        RAISE EXCEPTION 'Las condiciones de la membresía % están congeladas (socio, plan, fechas y precio)', OLD.id_membresia
              USING ERRCODE = 'GY007';
    END IF;

    IF OLD.estado = 'cancelada' AND NEW.estado IS DISTINCT FROM 'cancelada' THEN
        RAISE EXCEPTION 'La membresía % está cancelada y no se puede reactivar', OLD.id_membresia
              USING ERRCODE = 'GY007';
    END IF;

    IF OLD.estado = 'activa' AND NEW.estado = 'cancelada' THEN
        NEW.fecha_cancelacion := now();
    ELSE
        NEW.fecha_cancelacion := OLD.fecha_cancelacion;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_membresias_condiciones
    BEFORE INSERT OR UPDATE ON membresias
    FOR EACH ROW EXECUTE FUNCTION fn_trg_membresias_condiciones();

-- ---------------------------------------------------------------------------
-- trg_reservas_validar  -  BEFORE INSERT OR UPDATE OF estado ON reservas
-- SECURITY DEFINER porque (a) bajo RLS un cliente contaría solo sus reservas y
-- (b) SELECT ... FOR UPDATE sobre clases exige UPDATE en clases.
--
-- Nota sobre "quién": los BEFORE triggers se ejecutan ANTES de que PostgreSQL
-- evalúe el WITH CHECK de RLS. Para que un cliente que actúa sobre un socio
-- ajeno, o que intenta marcar asistencia, reciba 42501 (R25) en vez de un
-- error de negocio que además revelaría datos ajenos (p. ej. GY002 diría si
-- otro socio tiene membresía), la primera comprobación replica la regla de RLS
-- usando el rol de la sesión (current_setting('role'), que conserva el valor de
-- SET ROLE dentro de una función DEFINER). RLS sigue siendo la garantía final.
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_trg_reservas_validar()
RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_rol_sesion    TEXT := current_setting('role', true);
    v_clase         clases%ROWTYPE;
    v_socio_activo  BOOLEAN;
    v_fecha_clase   DATE;
    v_ocupadas      INTEGER;
BEGIN
    IF TG_OP = 'INSERT' THEN
        -- 0. Defensa R25 (ver nota): cliente solo para sí mismo.
        IF v_rol_sesion = 'gym_cliente'
           AND (fn_id_socio_sesion() IS NULL OR NEW.id_socio IS DISTINCT FROM fn_id_socio_sesion()) THEN
            RAISE EXCEPTION 'Permiso denegado: un cliente solo puede reservar para sí mismo'
                  USING ERRCODE = '42501';
        END IF;

        -- 1. Bloquear la clase: serializa todas las reservas de esa clase (R10).
        SELECT * INTO v_clase
          FROM clases c
         WHERE c.id_clase = NEW.id_clase
           FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'La clase % no existe', NEW.id_clase USING ERRCODE = 'GY005';
        END IF;

        -- 2. Toda reserva nace confirmada.
        IF NEW.estado IS DISTINCT FROM 'confirmada' THEN
            RAISE EXCEPTION 'Una reserva nueva debe crearse en estado confirmada' USING ERRCODE = 'GY003';
        END IF;

        -- 3. Clase programada y futura (R13).
        IF v_clase.estado <> 'programada' THEN
            RAISE EXCEPTION 'La clase % está cancelada', NEW.id_clase USING ERRCODE = 'GY003';
        END IF;
        IF v_clase.inicio <= now() THEN
            RAISE EXCEPTION 'La clase % ya inició o terminó; solo se reservan clases futuras', NEW.id_clase
                  USING ERRCODE = 'GY003';
        END IF;

        -- 4. Socio existente y activo (R16). Se bloquea su fila: serializa las
        --    reservas del mismo socio en clases distintas (R15 ante concurrencia)
        --    y las coordina con sp_cancelar_membresia y sp_vender_membresia.
        SELECT s.activo INTO v_socio_activo
          FROM socios s
         WHERE s.id_socio = NEW.id_socio
           FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'El socio % no existe', NEW.id_socio USING ERRCODE = 'GY005';
        END IF;
        IF NOT v_socio_activo THEN
            RAISE EXCEPTION 'El socio % está inactivo', NEW.id_socio USING ERRCODE = 'GY006';
        END IF;

        -- 5. Sin duplicado activo (R14). El índice único es la garantía final.
        IF EXISTS (SELECT 1 FROM reservas r
                    WHERE r.id_socio = NEW.id_socio
                      AND r.id_clase = NEW.id_clase
                      AND r.estado <> 'cancelada') THEN
            RAISE EXCEPTION 'El socio ya tiene una reserva activa en esta clase'
                  USING ERRCODE = '23505', CONSTRAINT = 'uq_reservas_socio_clase_activa';
        END IF;

        -- 6. Membresía vigente en la FECHA DE LA CLASE, hora de Bogotá (R12, R20).
        v_fecha_clase := (v_clase.inicio AT TIME ZONE 'America/Bogota')::date;
        IF fn_membresia_vigente(NEW.id_socio, v_fecha_clase) IS NULL THEN
            RAISE EXCEPTION 'El socio no tiene membresía vigente para la fecha de la clase (%)', v_fecha_clase
                  USING ERRCODE = 'GY002';
        END IF;

        -- 7. Sin cruce con otra reserva del socio en clases programadas (R15).
        IF EXISTS (SELECT 1
                     FROM reservas r
                     JOIN clases c ON c.id_clase = r.id_clase
                    WHERE r.id_socio = NEW.id_socio
                      AND r.estado <> 'cancelada'
                      AND c.estado = 'programada'
                      AND c.id_clase <> NEW.id_clase
                      AND tstzrange(c.inicio, c.fin, '[)') && tstzrange(v_clase.inicio, v_clase.fin, '[)')) THEN
            RAISE EXCEPTION 'El socio ya tiene una reserva en una clase que se cruza en horario'
                  USING ERRCODE = 'GY004';
        END IF;

        -- 8. Cupo (R10). Conteo global con la clase bloqueada.
        SELECT count(*) INTO v_ocupadas
          FROM reservas r
         WHERE r.id_clase = NEW.id_clase
           AND r.estado <> 'cancelada';
        IF v_ocupadas >= v_clase.cupo_maximo THEN
            RAISE EXCEPTION 'La clase no tiene cupos disponibles' USING ERRCODE = 'GY001';
        END IF;

        NEW.fecha_reserva     := now();
        NEW.fecha_cancelacion := NULL;
        RETURN NEW;
    END IF;

    -- UPDATE OF estado: transiciones de R17.
    -- Defensa R25: un cliente solo puede llevar una reserva a 'cancelada'.
    IF v_rol_sesion = 'gym_cliente' AND NEW.estado IS DISTINCT FROM 'cancelada' THEN
        RAISE EXCEPTION 'Permiso denegado: un cliente solo puede cancelar sus reservas'
              USING ERRCODE = '42501';
    END IF;

    IF OLD.estado = 'cancelada' THEN
        RAISE EXCEPTION 'La reserva % está cancelada; es un estado final', OLD.id_reserva
              USING ERRCODE = 'GY003';
    END IF;

    IF NEW.estado = OLD.estado THEN
        NEW.fecha_cancelacion := OLD.fecha_cancelacion;
        RETURN NEW;  -- sin cambio real
    END IF;

    SELECT * INTO v_clase FROM clases c WHERE c.id_clase = NEW.id_clase;

    IF OLD.estado = 'confirmada' AND NEW.estado = 'cancelada' THEN
        -- D3: se puede cancelar hasta el inicio de la clase.
        IF now() >= v_clase.inicio THEN
            RAISE EXCEPTION 'La clase ya inició; la reserva no se puede cancelar' USING ERRCODE = 'GY003';
        END IF;
    ELSIF OLD.estado = 'confirmada' AND NEW.estado IN ('asistio', 'no_asistio') THEN
        IF v_clase.estado = 'cancelada' THEN
            RAISE EXCEPTION 'La clase está cancelada; no se registra asistencia' USING ERRCODE = 'GY003';
        END IF;
        IF now() < v_clase.inicio THEN
            RAISE EXCEPTION 'La asistencia solo se registra desde el inicio de la clase' USING ERRCODE = 'GY003';
        END IF;
    ELSIF OLD.estado IN ('asistio', 'no_asistio') AND NEW.estado IN ('asistio', 'no_asistio') THEN
        NULL;  -- corrección de asistencia
    ELSE
        RAISE EXCEPTION 'Transición de reserva no permitida: % -> %', OLD.estado, NEW.estado
              USING ERRCODE = 'GY003';
    END IF;

    NEW.fecha_cancelacion := CASE WHEN NEW.estado = 'cancelada' THEN now() END;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_reservas_validar
    BEFORE INSERT OR UPDATE OF estado ON reservas
    FOR EACH ROW EXECUTE FUNCTION fn_trg_reservas_validar();

-- ---------------------------------------------------------------------------
-- trg_clases_validar_cupo (D7)  -  BEFORE UPDATE OF cupo_maximo ON clases
-- DEFINER para contar todas las reservas sin importar quién actualiza.
-- El UPDATE ya tiene bloqueada la fila de la clase, lo que lo serializa con
-- trg_reservas_validar (que la bloquea con FOR UPDATE).
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_trg_clases_validar_cupo()
RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_ocupadas INTEGER;
BEGIN
    IF NEW.cupo_maximo < OLD.cupo_maximo THEN
        SELECT count(*) INTO v_ocupadas
          FROM reservas r
         WHERE r.id_clase = NEW.id_clase
           AND r.estado <> 'cancelada';
        IF NEW.cupo_maximo < v_ocupadas THEN
            RAISE EXCEPTION 'El cupo (%) no puede ser menor que las reservas que ocupan cupo (%)',
                  NEW.cupo_maximo, v_ocupadas
                  USING ERRCODE = 'GY003';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_clases_validar_cupo
    BEFORE UPDATE OF cupo_maximo ON clases
    FOR EACH ROW EXECUTE FUNCTION fn_trg_clases_validar_cupo();

-- ---------------------------------------------------------------------------
-- trg_clases_validar_recursos  -  BEFORE INSERT OR UPDATE OF id_sede, id_instructor
-- Implementa las reglas del diccionario 4.1 ("una sede inactiva no admite clases
-- nuevas") y 4.7 ("un instructor inactivo no recibe clases nuevas"), que ninguna
-- restricción declarativa puede expresar. Error GY006 (recurso inactivo, 409).
-- Si la sede o el instructor no existen, deja que la FK responda (23503).
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_trg_clases_validar_recursos()
RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
BEGIN
    IF TG_OP = 'INSERT' OR NEW.id_sede IS DISTINCT FROM OLD.id_sede THEN
        IF EXISTS (SELECT 1 FROM sedes s WHERE s.id_sede = NEW.id_sede AND NOT s.activa) THEN
            RAISE EXCEPTION 'La sede % está inactiva y no admite clases nuevas', NEW.id_sede
                  USING ERRCODE = 'GY006';
        END IF;
    END IF;
    IF TG_OP = 'INSERT' OR NEW.id_instructor IS DISTINCT FROM OLD.id_instructor THEN
        IF EXISTS (SELECT 1 FROM instructores i WHERE i.id_instructor = NEW.id_instructor AND NOT i.activo) THEN
            RAISE EXCEPTION 'El instructor % está inactivo y no recibe clases nuevas', NEW.id_instructor
                  USING ERRCODE = 'GY006';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER trg_clases_validar_recursos
    BEFORE INSERT OR UPDATE OF id_sede, id_instructor ON clases
    FOR EACH ROW EXECUTE FUNCTION fn_trg_clases_validar_recursos();

-- ---------------------------------------------------------------------------
-- trg_<tabla>_notificar (R29): avisos en tiempo real con LISTEN/NOTIFY.
-- Tras cada cambio confirmado, la base publica en el canal 'gym_cambios' qué
-- tabla cambió, la operación y, si aplica, la clase afectada. La API escucha el
-- canal y lo reenvía a los navegadores (GET /eventos), que recargan lo que ven.
-- Sin datos personales en el aviso: cada cliente vuelve a consultar por la API,
-- con su rol y RLS. NOTIFY se entrega solo al COMMIT: una operación revertida
-- no avisa. Avisos idénticos dentro de una transacción se fusionan en uno.
-- ---------------------------------------------------------------------------
CREATE FUNCTION fn_trg_notificar_cambio()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_fila jsonb := to_jsonb(COALESCE(NEW, OLD));
BEGIN
    PERFORM pg_notify('gym_cambios', json_build_object(
        'tabla',    TG_TABLE_NAME,
        'op',       TG_OP,
        'id_clase', (v_fila ->> 'id_clase')::integer
    )::text);
    RETURN NULL;   -- AFTER: el valor de retorno se ignora
END;
$$;
COMMENT ON FUNCTION fn_trg_notificar_cambio() IS 'Publica en el canal gym_cambios cada cambio confirmado (R29).';

CREATE TRIGGER trg_reservas_notificar   AFTER INSERT OR UPDATE OR DELETE ON reservas   FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_clases_notificar     AFTER INSERT OR UPDATE OR DELETE ON clases     FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_membresias_notificar AFTER INSERT OR UPDATE OR DELETE ON membresias FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_pagos_notificar      AFTER INSERT OR UPDATE OR DELETE ON pagos      FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_planes_notificar     AFTER INSERT OR UPDATE OR DELETE ON planes     FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_socios_notificar     AFTER INSERT OR UPDATE OR DELETE ON socios     FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();
CREATE TRIGGER trg_usuarios_notificar   AFTER INSERT OR UPDATE OR DELETE ON usuarios   FOR EACH ROW EXECUTE FUNCTION fn_trg_notificar_cambio();

RESET ROLE;
