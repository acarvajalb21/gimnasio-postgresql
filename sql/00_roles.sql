-- =============================================================================
-- 00_roles.sql  -  Extensiones, roles del clúster y privilegios de base/esquema
-- Ejecuta: superusuario (postgres). Orden: 1 de 9.
--
-- Idempotente respecto a los roles: los roles son globales del clúster, así que
-- este script puede ejecutarse sobre una base nueva (p. ej. gimnasio_test) en un
-- servidor donde los roles ya existen. Nunca usa un nombre de base fijo: todo lo
-- que depende de la base usa current_database().
--
-- La contraseña de gym_api NO se fija aquí (ver 01_gym_api_password.sh).
-- =============================================================================

-- Extensiones: se crean como superusuario antes de cambiar al rol gym_owner (7.1.5).
CREATE EXTENSION IF NOT EXISTS pgcrypto;    -- crypt(), gen_salt('bf') para bcrypt
CREATE EXTENSION IF NOT EXISTS btree_gist;  -- '=' sobre enteros dentro de EXCLUDE USING gist

DO $$
DECLARE
    v_rol text;
BEGIN
    -- Roles NOLOGIN: dueño de los objetos y roles funcionales de la aplicación.
    FOREACH v_rol IN ARRAY ARRAY['gym_owner', 'gym_admin', 'gym_recepcion', 'gym_cliente'] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_rol) THEN
            BEGIN
                EXECUTE format('CREATE ROLE %I NOLOGIN', v_rol);
            EXCEPTION WHEN duplicate_object THEN
                NULL;  -- otra sesión lo creó a la vez (p. ej. dos bases de prueba en paralelo)
            END;
        END IF;
        EXECUTE format('ALTER ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                       'NOREPLICATION NOBYPASSRLS', v_rol);
    END LOOP;

    -- Único usuario de conexión de la API. NOINHERIT como defensa adicional:
    -- la pertenencia a los roles funcionales se concede además con INHERIT FALSE.
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gym_api') THEN
        BEGIN
            CREATE ROLE gym_api LOGIN NOINHERIT;
        EXCEPTION WHEN duplicate_object THEN
            NULL;
        END;
    END IF;
    ALTER ROLE gym_api LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE
                       NOREPLICATION NOBYPASSRLS;

    -- D10 / R20: hora local de Colombia por defecto en las sesiones de esta base.
    -- (Las funciones no dependen de esto: usan AT TIME ZONE 'America/Bogota'.)
    EXECUTE format('ALTER DATABASE %I SET timezone TO %L', current_database(), 'America/Bogota');

    -- Cierre por defecto: nadie se conecta salvo gym_api (y los superusuarios).
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM PUBLIC', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO gym_api', current_database());
END
$$;

-- 7.1.1: gym_api no hereda privilegios; solo puede asumir los roles con SET ROLE.
GRANT gym_admin, gym_recepcion, gym_cliente TO gym_api WITH INHERIT FALSE, SET TRUE;

-- Esquema public: solo gym_owner crea objetos; los demás roles solo lo usan.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO gym_owner;
GRANT USAGE ON SCHEMA public TO gym_admin, gym_recepcion, gym_cliente, gym_api;

-- PostgreSQL concede EXECUTE a PUBLIC en toda función nueva. Se desactiva para las
-- rutinas de gym_owner en esta base; 07_security.sql además lo revoca explícitamente.
ALTER DEFAULT PRIVILEGES FOR ROLE gym_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
