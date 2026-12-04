-- =============================================================================
-- 02_schema.sql  -  Tablas, restricciones declarativas e índices (modelo sección 4)
-- Ejecuta: superusuario, que asume gym_owner (dueño de todos los objetos, D21).
-- Orden: 3 de 9.
--
-- Convenciones (sección 4): montos NUMERIC(12,2) en COP; instantes TIMESTAMPTZ;
-- fechas de calendario DATE; estados y roles VARCHAR + CHECK (D9); claves
-- subrogadas INTEGER GENERATED ALWAYS AS IDENTITY; todas las FK ON DELETE RESTRICT.
-- Los nombres de restricciones son estables: la API y QA pueden leerlos en
-- diag.constraint_name para dar mensajes precisos.
-- =============================================================================
SET ROLE gym_owner;

-- ---------------------------------------------------------------------------
-- 4.1 sedes: un local físico del gimnasio.
-- ---------------------------------------------------------------------------
CREATE TABLE sedes (
    id_sede     INTEGER GENERATED ALWAYS AS IDENTITY,
    nombre      VARCHAR(80)  NOT NULL,
    direccion   VARCHAR(150) NOT NULL,
    ciudad      VARCHAR(60)  NOT NULL,
    telefono    VARCHAR(20),
    activa      BOOLEAN      NOT NULL DEFAULT true,
    CONSTRAINT pk_sedes PRIMARY KEY (id_sede),
    CONSTRAINT uq_sedes_nombre UNIQUE (nombre),
    CONSTRAINT ck_sedes_nombre_no_vacio CHECK (btrim(nombre) <> '')
);
COMMENT ON TABLE sedes IS 'Local físico del gimnasio. activa=false es baja lógica: no admite clases nuevas.';

-- ---------------------------------------------------------------------------
-- 4.2 planes: oferta comercial vigente hoy (precio y duración ACTUALES).
-- ---------------------------------------------------------------------------
CREATE TABLE planes (
    id_plan        INTEGER GENERATED ALWAYS AS IDENTITY,
    nombre         VARCHAR(60)   NOT NULL,
    descripcion    TEXT,
    precio         NUMERIC(12,2) NOT NULL,
    duracion_dias  SMALLINT      NOT NULL,
    activo         BOOLEAN       NOT NULL DEFAULT true,
    CONSTRAINT pk_planes PRIMARY KEY (id_plan),
    CONSTRAINT uq_planes_nombre UNIQUE (nombre),
    CONSTRAINT ck_planes_nombre_no_vacio CHECK (btrim(nombre) <> ''),
    CONSTRAINT ck_planes_precio CHECK (precio > 0),
    CONSTRAINT ck_planes_duracion CHECK (duracion_dias BETWEEN 1 AND 730)
);
COMMENT ON TABLE planes IS 'Plan vigente hoy. Cambiar precio o duración no afecta membresías ya vendidas (R01, R02).';

-- ---------------------------------------------------------------------------
-- 4.3 socios: persona inscrita como cliente.
-- ---------------------------------------------------------------------------
CREATE TABLE socios (
    id_socio          INTEGER GENERATED ALWAYS AS IDENTITY,
    documento         VARCHAR(20)  NOT NULL,
    nombres           VARCHAR(60)  NOT NULL,
    apellidos         VARCHAR(60)  NOT NULL,
    email             VARCHAR(120) NOT NULL,
    telefono          VARCHAR(20),
    fecha_nacimiento  DATE,
    fecha_registro    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    activo            BOOLEAN      NOT NULL DEFAULT true,
    CONSTRAINT pk_socios PRIMARY KEY (id_socio),
    CONSTRAINT uq_socios_documento UNIQUE (documento),
    CONSTRAINT ck_socios_nombres_no_vacios CHECK (btrim(nombres) <> '' AND btrim(apellidos) <> ''),
    CONSTRAINT ck_socios_email CHECK (email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    CONSTRAINT ck_socios_fecha_nacimiento CHECK (fecha_nacimiento > DATE '1900-01-01')
);
-- D12: email único sin distinguir mayúsculas.
CREATE UNIQUE INDEX uq_socios_email ON socios (lower(email));
COMMENT ON TABLE socios IS 'Socio del gimnasio. activo=false: no puede comprar ni reservar (R05, R16).';

-- ---------------------------------------------------------------------------
-- 4.4 usuarios: cuenta de acceso con un rol. password_hash nunca se expone.
-- ---------------------------------------------------------------------------
CREATE TABLE usuarios (
    id_usuario      INTEGER GENERATED ALWAYS AS IDENTITY,
    login           VARCHAR(40) NOT NULL,
    password_hash   TEXT        NOT NULL,
    rol             VARCHAR(10) NOT NULL,
    id_socio        INTEGER,
    activo          BOOLEAN     NOT NULL DEFAULT true,
    fecha_creacion  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT pk_usuarios PRIMARY KEY (id_usuario),
    CONSTRAINT ck_usuarios_login CHECK (login ~ '^[A-Za-z0-9._-]{3,40}$'),
    CONSTRAINT ck_usuarios_password_hash CHECK (password_hash LIKE '$2%'),
    CONSTRAINT ck_usuarios_rol CHECK (rol IN ('admin', 'recepcion', 'cliente')),
    CONSTRAINT fk_usuarios_socio FOREIGN KEY (id_socio) REFERENCES socios (id_socio) ON DELETE RESTRICT,
    CONSTRAINT uq_usuarios_socio UNIQUE (id_socio),
    -- R22: rol cliente <=> tiene socio.
    CONSTRAINT ck_usuarios_rol_socio CHECK ((rol = 'cliente') = (id_socio IS NOT NULL))
);
-- D12: login único sin distinguir mayúsculas; también es el índice de fn_autenticar.
CREATE UNIQUE INDEX uq_usuarios_login ON usuarios (lower(login));
COMMENT ON TABLE usuarios IS 'Cuenta de acceso. Se crea solo con sp_crear_usuario (hash bcrypt generado en la base).';

-- ---------------------------------------------------------------------------
-- 4.5 membresias: compra concreta de un plan, con condiciones congeladas.
-- ---------------------------------------------------------------------------
CREATE TABLE membresias (
    id_membresia       INTEGER GENERATED ALWAYS AS IDENTITY,
    id_socio           INTEGER       NOT NULL,
    id_plan            INTEGER       NOT NULL,
    fecha_inicio       DATE          NOT NULL,
    fecha_fin          DATE          NOT NULL,   -- la calcula trg_membresias_condiciones (R02)
    precio_acordado    NUMERIC(12,2) NOT NULL,   -- lo copia trg_membresias_condiciones (R01)
    estado             VARCHAR(10)   NOT NULL DEFAULT 'activa',
    fecha_compra       TIMESTAMPTZ   NOT NULL DEFAULT now(),
    fecha_cancelacion  TIMESTAMPTZ,
    CONSTRAINT pk_membresias PRIMARY KEY (id_membresia),
    CONSTRAINT fk_membresias_socio FOREIGN KEY (id_socio) REFERENCES socios (id_socio) ON DELETE RESTRICT,
    CONSTRAINT fk_membresias_plan  FOREIGN KEY (id_plan)  REFERENCES planes (id_plan)  ON DELETE RESTRICT,
    CONSTRAINT ck_membresias_fechas CHECK (fecha_fin >= fecha_inicio),
    CONSTRAINT ck_membresias_precio CHECK (precio_acordado > 0),
    CONSTRAINT ck_membresias_estado CHECK (estado IN ('activa', 'cancelada')),
    CONSTRAINT ck_membresias_cancelacion CHECK ((estado = 'cancelada') = (fecha_cancelacion IS NOT NULL)),
    -- R04: un socio no tiene dos membresías no canceladas que se crucen (23P01).
    CONSTRAINT ex_membresias_sin_solape EXCLUDE USING gist (
        id_socio WITH =,
        daterange(fecha_inicio, fecha_fin, '[]') WITH &&
    ) WHERE (estado <> 'cancelada')
);
-- El índice GiST de la exclusión es parcial (excluye canceladas). El estado de
-- cuenta de un socio incluye también las canceladas, así que se añade un btree.
CREATE INDEX ix_membresias_socio ON membresias (id_socio);
COMMENT ON TABLE membresias IS 'Venta de un plan. precio_acordado y fecha_fin quedan congelados (R01-R03). Vigente/vencida/futura se calcula.';

-- ---------------------------------------------------------------------------
-- 4.6 pagos: dinero recibido por una membresía y quién lo cobró.
-- ---------------------------------------------------------------------------
CREATE TABLE pagos (
    id_pago              INTEGER GENERATED ALWAYS AS IDENTITY,
    id_membresia         INTEGER       NOT NULL,
    id_usuario_registro  INTEGER,                 -- NULL solo en el histórico del seed
    monto                NUMERIC(12,2) NOT NULL,
    metodo               VARCHAR(15)   NOT NULL,
    referencia           VARCHAR(60),
    fecha_pago           TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CONSTRAINT pk_pagos PRIMARY KEY (id_pago),
    CONSTRAINT fk_pagos_membresia FOREIGN KEY (id_membresia) REFERENCES membresias (id_membresia) ON DELETE RESTRICT,
    CONSTRAINT fk_pagos_usuario FOREIGN KEY (id_usuario_registro) REFERENCES usuarios (id_usuario) ON DELETE RESTRICT,
    CONSTRAINT ck_pagos_monto CHECK (monto > 0),
    CONSTRAINT ck_pagos_metodo CHECK (metodo IN ('efectivo', 'tarjeta', 'transferencia'))
);
CREATE UNIQUE INDEX uq_pagos_referencia ON pagos (referencia) WHERE referencia IS NOT NULL;
CREATE INDEX ix_pagos_membresia ON pagos (id_membresia);           -- estado de cuenta, saldo
CREATE INDEX ix_pagos_usuario   ON pagos (id_usuario_registro);    -- recaudo por usuario (consulta 4)
COMMENT ON TABLE pagos IS 'Pago de una membresía. Solo entra por sp_vender_membresia; nadie lo modifica ni borra (R26).';

-- ---------------------------------------------------------------------------
-- 4.7 instructores
-- ---------------------------------------------------------------------------
CREATE TABLE instructores (
    id_instructor  INTEGER GENERATED ALWAYS AS IDENTITY,
    documento      VARCHAR(20)  NOT NULL,
    nombres        VARCHAR(60)  NOT NULL,
    apellidos      VARCHAR(60)  NOT NULL,
    email          VARCHAR(120) NOT NULL,
    especialidad   VARCHAR(80),
    activo         BOOLEAN      NOT NULL DEFAULT true,
    CONSTRAINT pk_instructores PRIMARY KEY (id_instructor),
    CONSTRAINT uq_instructores_documento UNIQUE (documento),
    CONSTRAINT ck_instructores_nombres_no_vacios CHECK (btrim(nombres) <> '' AND btrim(apellidos) <> ''),
    CONSTRAINT ck_instructores_email CHECK (email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$')
);
CREATE UNIQUE INDEX uq_instructores_email ON instructores (lower(email));

-- ---------------------------------------------------------------------------
-- 4.8 actividades
-- ---------------------------------------------------------------------------
CREATE TABLE actividades (
    id_actividad  INTEGER GENERATED ALWAYS AS IDENTITY,
    nombre        VARCHAR(60) NOT NULL,
    descripcion   TEXT,
    intensidad    VARCHAR(5)  NOT NULL,
    CONSTRAINT pk_actividades PRIMARY KEY (id_actividad),
    CONSTRAINT uq_actividades_nombre UNIQUE (nombre),
    CONSTRAINT ck_actividades_nombre_no_vacio CHECK (btrim(nombre) <> ''),
    CONSTRAINT ck_actividades_intensidad CHECK (intensidad IN ('baja', 'media', 'alta'))
);

-- ---------------------------------------------------------------------------
-- 4.9 clases: sesión concreta de una actividad.
-- ---------------------------------------------------------------------------
CREATE TABLE clases (
    id_clase            INTEGER GENERATED ALWAYS AS IDENTITY,
    id_actividad        INTEGER      NOT NULL,
    id_sede             INTEGER      NOT NULL,
    id_instructor       INTEGER      NOT NULL,
    inicio              TIMESTAMPTZ  NOT NULL,
    fin                 TIMESTAMPTZ  NOT NULL,
    cupo_maximo         SMALLINT     NOT NULL,
    estado              VARCHAR(12)  NOT NULL DEFAULT 'programada',
    motivo_cancelacion  VARCHAR(200),
    CONSTRAINT pk_clases PRIMARY KEY (id_clase),
    CONSTRAINT fk_clases_actividad  FOREIGN KEY (id_actividad)  REFERENCES actividades (id_actividad)   ON DELETE RESTRICT,
    CONSTRAINT fk_clases_sede       FOREIGN KEY (id_sede)       REFERENCES sedes (id_sede)               ON DELETE RESTRICT,
    CONSTRAINT fk_clases_instructor FOREIGN KEY (id_instructor) REFERENCES instructores (id_instructor) ON DELETE RESTRICT,
    CONSTRAINT ck_clases_horario CHECK (fin > inicio AND fin - inicio <= INTERVAL '4 hours'),
    CONSTRAINT ck_clases_cupo CHECK (cupo_maximo BETWEEN 1 AND 200),
    CONSTRAINT ck_clases_estado CHECK (estado IN ('programada', 'cancelada')),
    CONSTRAINT ck_clases_motivo CHECK ((estado = 'cancelada') = (motivo_cancelacion IS NOT NULL)),
    -- R09: un instructor no dicta dos clases programadas que se crucen; [inicio, fin) (23P01).
    CONSTRAINT ex_clases_instructor_sin_choque EXCLUDE USING gist (
        id_instructor WITH =,
        tstzrange(inicio, fin, '[)') WITH &&
    ) WHERE (estado = 'programada')
);
CREATE INDEX ix_clases_inicio      ON clases (inicio);            -- agenda y clases futuras
CREATE INDEX ix_clases_sede_inicio ON clases (id_sede, inicio);   -- agenda por sede
COMMENT ON TABLE clases IS 'Sesión de una actividad. "Finalizada" se deduce de fin < now(). Cancelar con sp_cancelar_clase.';

-- ---------------------------------------------------------------------------
-- 4.10 reservas: solicitud de un socio para ocupar un cupo.
-- ---------------------------------------------------------------------------
CREATE TABLE reservas (
    id_reserva         INTEGER GENERATED ALWAYS AS IDENTITY,
    id_socio           INTEGER      NOT NULL,
    id_clase           INTEGER      NOT NULL,
    estado             VARCHAR(12)  NOT NULL DEFAULT 'confirmada',
    fecha_reserva      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    fecha_cancelacion  TIMESTAMPTZ,
    CONSTRAINT pk_reservas PRIMARY KEY (id_reserva),
    CONSTRAINT fk_reservas_socio FOREIGN KEY (id_socio) REFERENCES socios (id_socio) ON DELETE RESTRICT,
    CONSTRAINT fk_reservas_clase FOREIGN KEY (id_clase) REFERENCES clases (id_clase) ON DELETE RESTRICT,
    CONSTRAINT ck_reservas_estado CHECK (estado IN ('confirmada', 'cancelada', 'asistio', 'no_asistio')),
    CONSTRAINT ck_reservas_cancelacion CHECK ((estado = 'cancelada') = (fecha_cancelacion IS NOT NULL))
);
-- R14: una reserva activa por socio y clase (23505). Es la garantía final ante concurrencia.
CREATE UNIQUE INDEX uq_reservas_socio_clase_activa ON reservas (id_socio, id_clase) WHERE estado <> 'cancelada';
-- Conteo de cupo ocupado (trigger, vista de ocupación, fn_cupos_disponibles).
CREATE INDEX ix_reservas_clase_activas ON reservas (id_clase) WHERE estado <> 'cancelada';
-- Reservas de un socio (RLS del cliente, solapamiento R15, cancelación de membresía).
CREATE INDEX ix_reservas_socio ON reservas (id_socio);
COMMENT ON TABLE reservas IS 'Reserva de cupo. Ocupan cupo: confirmada, asistio, no_asistio. cancelada es estado final (R17).';

RESET ROLE;
