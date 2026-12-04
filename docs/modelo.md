# Modelo de datos: Gimnasio con membresías y clases de cupo limitado

Estado: **modelo aprobado e implementado.** Alineado con los scripts de la sección 7.7. Este documento define el modelo. No contiene SQL de implementación.

Stack previsto: PostgreSQL 16, FastAPI con psycopg 3 y Docker Compose (contenedores `db` y `app`).

---

## 1. Problema, usuarios y operaciones

### Problema

Una cadena de gimnasios con varias sedes vende planes de membresía (mensual, trimestral, anual) y ofrece clases grupales con cupo limitado, como spinning, yoga o funcional. Hoy tiene tres problemas:

1. Las clases se sobrevenden cuando dos personas reservan el último cupo al mismo tiempo.
2. Algunos socios reservan clases para fechas en que su membresía ya no está vigente.
3. Cuando sube el precio de un plan, se pierde el valor que pagó cada socio, y los reportes de ingresos quedan mal.

Además, cada tipo de usuario debe ver y hacer solo lo que le corresponde. Un cliente no debe ver los pagos de otro socio ni cambiar precios.

La base de datos debe garantizar estas reglas por sí misma, sin depender de que la aplicación las respete.

### Usuarios del sistema (roles)

| Rol | Uso principal |
|---|---|
| `admin` | Ve todo. Administra catálogos (sedes, planes y precios, actividades, instructores, clases), cancela clases y membresías, y gestiona usuarios. |
| `recepcion` | Registra y edita socios, cobra (vende membresías con su pago), consulta el estado de cuenta de cualquier socio, ve clases y ocupación, reserva y cancela en nombre de un socio y marca asistencia. |
| `cliente` | Es un socio con acceso propio. Ve clases y ocupación, reserva para sí mismo, cancela sus reservas y consulta su membresía, sus pagos y sus reservas. |

### Operaciones principales

| Operación | Mecanismo en la base | Endpoint previsto |
|---|---|---|
| Iniciar sesión | `fn_autenticar` | `POST /auth/login` |
| CRUD de sedes, planes, actividades, instructores | Tablas con baja lógica | `/sedes`, `/planes`, `/actividades`, `/instructores` |
| Registrar y editar socios | Tabla `socios` | `/socios` |
| Crear usuarios | `sp_crear_usuario` | `POST /usuarios` |
| Crear cuenta de cliente (registro público) | `sp_registrar_cliente` | `POST /auth/registro` |
| Avisar cambios en vivo a las pantallas | `trg_<tabla>_notificar` + `pg_notify` / `LISTEN` | `GET /eventos` (SSE) |
| Programar clases y ajustar cupo | INSERT/UPDATE en `clases` (exclusión de instructor, `trg_clases_validar_cupo`, `trg_clases_validar_recursos`) | `POST /clases`, `PATCH /clases/{id}` |
| Vender membresía con su pago | `sp_vender_membresia` | `POST /membresias` |
| Cancelar membresía | `sp_cancelar_membresia` | `POST /membresias/{id}/cancelar` |
| Reservar clase | `sp_reservar_clase`, validada por `trg_reservas_validar` | `POST /reservas` |
| Cancelar reserva o marcar asistencia | UPDATE de `reservas.estado` | `PATCH /reservas/{id}` |
| Cancelar una clase completa | `sp_cancelar_clase` | `POST /clases/{id}/cancelar` |
| Consultar ocupación | `vw_ocupacion_clases`, `fn_cupos_disponibles` | `GET /clases/ocupacion` |
| Estado de cuenta | `vw_membresias_estado` + `pagos` | `GET /socios/{id}/estado-cuenta` (personal) y `GET /me/estado-cuenta` (cliente) |

`DELETE` sobre catálogos solo prospera si la fila no tiene historia. Si la tiene, la FK `RESTRICT` lo impide, la API responde 409 y se usa la baja lógica.

---

## 2. Diagrama entidad-relación

```mermaid
erDiagram
    SOCIOS ||--o{ MEMBRESIAS : "compra"
    PLANES ||--o{ MEMBRESIAS : "se vende como"
    MEMBRESIAS ||--o{ PAGOS : "se paga con"
    SOCIOS ||--o{ RESERVAS : "hace"
    CLASES ||--o{ RESERVAS : "recibe"
    ACTIVIDADES ||--o{ CLASES : "se programa como"
    SEDES ||--o{ CLASES : "aloja"
    INSTRUCTORES ||--o{ CLASES : "dicta"
    SOCIOS ||--o| USUARIOS : "accede como"
    USUARIOS |o--o{ PAGOS : "registra"

    SEDES {
        int id_sede PK
        varchar nombre UK
        varchar direccion
        varchar ciudad
        varchar telefono "NULL"
        boolean activa
    }
    PLANES {
        int id_plan PK
        varchar nombre UK
        text descripcion "NULL"
        numeric precio
        smallint duracion_dias
        boolean activo
    }
    SOCIOS {
        int id_socio PK
        varchar documento UK
        varchar nombres
        varchar apellidos
        varchar email UK
        varchar telefono "NULL"
        date fecha_nacimiento "NULL"
        timestamptz fecha_registro
        boolean activo
    }
    USUARIOS {
        int id_usuario PK
        varchar login UK
        text password_hash
        varchar rol
        int id_socio FK "NULL, UK; obligatorio si rol=cliente"
        boolean activo
        timestamptz fecha_creacion
    }
    MEMBRESIAS {
        int id_membresia PK
        int id_socio FK
        int id_plan FK
        date fecha_inicio
        date fecha_fin "congelada"
        numeric precio_acordado "congelado"
        varchar estado
        timestamptz fecha_compra
        timestamptz fecha_cancelacion "NULL"
    }
    PAGOS {
        int id_pago PK
        int id_membresia FK
        int id_usuario_registro FK "NULL"
        numeric monto
        varchar metodo
        varchar referencia "NULL, UK si no es NULL"
        timestamptz fecha_pago
    }
    INSTRUCTORES {
        int id_instructor PK
        varchar documento UK
        varchar nombres
        varchar apellidos
        varchar email UK
        varchar especialidad "NULL"
        boolean activo
    }
    ACTIVIDADES {
        int id_actividad PK
        varchar nombre UK
        text descripcion "NULL"
        varchar intensidad
    }
    CLASES {
        int id_clase PK
        int id_actividad FK
        int id_sede FK
        int id_instructor FK
        timestamptz inicio
        timestamptz fin
        smallint cupo_maximo
        varchar estado
        varchar motivo_cancelacion "NULL"
    }
    RESERVAS {
        int id_reserva PK
        int id_socio FK
        int id_clase FK
        varchar estado
        timestamptz fecha_reserva
        timestamptz fecha_cancelacion "NULL"
    }
```

### Cardinalidades

| Relación | Cardinalidad | Lectura |
|---|---|---|
| socios → membresias | 1 : 0..N | Un socio puede tener ninguna o muchas membresías a lo largo del tiempo. Cada membresía es de un único socio. |
| planes → membresias | 1 : 0..N | Un plan se vende muchas veces. Cada membresía corresponde a un único plan. |
| membresias → pagos | 1 : 0..N (en v1, exactamente 1) | La tabla admite N pagos. En v1 `sp_vender_membresia` crea exactamente uno (D1). |
| socios ↔ clases (vía reservas) | N : M | Un socio reserva muchas clases y una clase tiene muchos socios. Las reservas que ocupan cupo nunca superan `cupo_maximo`. |
| actividades → clases | 1 : 0..N | Una actividad tiene muchas sesiones programadas. |
| sedes → clases | 1 : 0..N | Cada clase ocurre en una sede. |
| instructores → clases | 1 : 0..N | Cada clase la dicta un instructor, que no puede tener dos clases a la vez. |
| socios → usuarios | 1 : 0..1 | Un socio tiene como máximo un usuario de acceso. Un usuario con rol `cliente` pertenece a exactamente un socio; un usuario `admin` o `recepcion` no pertenece a ninguno. |
| usuarios → pagos | 0..1 : 0..N | Cada pago registra qué usuario lo cobró. Es nulo solo en los datos históricos del seed. |

---

## 3. Tablas: qué representa cada fila y justificación de 3FN

| Tabla | Una fila representa |
|---|---|
| `sedes` | Un local físico del gimnasio. |
| `planes` | Una oferta comercial **vigente hoy**: nombre, precio actual y duración actual. |
| `socios` | Una persona inscrita como cliente. |
| `usuarios` | Una cuenta de acceso al sistema con un rol. Si el rol es `cliente`, está vinculada a un socio. |
| `membresias` | Una compra concreta de un plan por un socio, con el precio y el período **pactados en ese momento**. |
| `pagos` | Un movimiento de dinero recibido para una membresía, y quién lo cobró. |
| `instructores` | Una persona que dicta clases. |
| `actividades` | Un tipo de clase del catálogo (Spinning, Yoga, Funcional). |
| `clases` | Una sesión concreta de una actividad, en una sede, con un instructor y un horario. |
| `reservas` | La solicitud de un socio para ocupar un cupo en una clase concreta, con su ciclo de vida. |

**Normalización:**

- Todas las claves son subrogadas (`INTEGER GENERATED ALWAYS AS IDENTITY`). Las claves naturales (documento, email, login, nombre) llevan `UNIQUE`.
- No hay grupos repetidos ni atributos multivaluados (1FN). Ninguna tabla tiene clave compuesta con dependencias parciales (2FN).
- **3FN:**
  - `clases` no guarda la ciudad de la sede ni el nombre del instructor.
  - `reservas` no guarda `id_membresia`. El socio se deduce de la membresía, así que guardar ambos crearía una dependencia transitiva. La vigencia se valida al reservar y se puede recalcular con `fn_membresia_vigente`.
  - `usuarios` no repite nombre ni email del socio. Se obtienen por `id_socio`.
- `membresias.precio_acordado` y `membresias.fecha_fin` **no son redundantes** con el plan. Son hechos históricos de la compra que dejan de coincidir con `planes` en cuanto este cambia. No se guarda `duracion_dias` en la membresía porque se deduce de `fecha_fin - fecha_inicio + 1`.
- No se guardan datos derivados del tiempo ni conteos:
  - "Clase finalizada" se deduce de `fin < now()`.
  - "Membresía vencida" se deduce de `fecha_fin < hoy`.
  - Las reservas ocupadas se calculan contando filas.

---

## 4. Diccionario de datos

Convenciones:
- Montos en `NUMERIC(12,2)`, moneda COP (D10).
- Instantes en `TIMESTAMPTZ`.
- Fechas de calendario en `DATE`.
- Estados y roles en `VARCHAR` con `CHECK` (D9).
- "Nulo: No" equivale a `NOT NULL`.

### 4.1 `sedes`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_sede | INTEGER | No | PK, identity | Identificador. |
| nombre | VARCHAR(80) | No | UNIQUE | Nombre comercial ("Sede Norte"). |
| direccion | VARCHAR(150) | No | | Dirección física. |
| ciudad | VARCHAR(60) | No | | Ciudad. |
| telefono | VARCHAR(20) | Sí | | Teléfono de contacto. |
| activa | BOOLEAN | No | DEFAULT true | Baja lógica. Una sede inactiva no admite clases nuevas (`trg_clases_validar_recursos`, `GY006`). |

### 4.2 `planes`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_plan | INTEGER | No | PK, identity | Identificador. |
| nombre | VARCHAR(60) | No | UNIQUE | "Mensual", "Trimestral", "Anual". |
| descripcion | TEXT | Sí | | Texto comercial. |
| precio | NUMERIC(12,2) | No | CHECK (precio > 0) | Precio **actual**. Cambiarlo no afecta membresías ya vendidas. |
| duracion_dias | SMALLINT | No | CHECK (duracion_dias BETWEEN 1 AND 730) | Duración **actual** en días. |
| activo | BOOLEAN | No | DEFAULT true | Un plan inactivo no se puede vender. |

### 4.3 `socios`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_socio | INTEGER | No | PK, identity | Identificador. |
| documento | VARCHAR(20) | No | UNIQUE | Documento de identidad. |
| nombres | VARCHAR(60) | No | | |
| apellidos | VARCHAR(60) | No | | |
| email | VARCHAR(120) | No | UNIQUE sobre `lower(email)` (D12) | Correo. |
| telefono | VARCHAR(20) | Sí | | |
| fecha_nacimiento | DATE | Sí | CHECK (fecha_nacimiento > DATE '1900-01-01') | |
| fecha_registro | TIMESTAMPTZ | No | DEFAULT now() | Alta en el sistema. |
| activo | BOOLEAN | No | DEFAULT true | Baja lógica. Un socio inactivo no puede comprar ni reservar. |

### 4.4 `usuarios`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_usuario | INTEGER | No | PK, identity | Identificador. |
| login | VARCHAR(40) | No | UNIQUE sobre `lower(login)`; CHECK (login ~ '^[A-Za-z0-9._-]{3,40}$') | Nombre de acceso. No distingue mayúsculas. |
| password_hash | TEXT | No | CHECK (password_hash LIKE '$2%') | Hash bcrypt generado con `crypt(p, gen_salt('bf', 10))` (pgcrypto). Nunca se almacena la contraseña en claro. |
| rol | VARCHAR(10) | No | CHECK IN ('admin','recepcion','cliente') | Determina el rol de PostgreSQL que asume la API. |
| id_socio | INTEGER | Sí | FK → socios, ON DELETE RESTRICT; UNIQUE; CHECK ((rol = 'cliente') = (id_socio IS NOT NULL)) | Obligatorio para `cliente` y prohibido para los demás roles. Un socio tiene como máximo un usuario. |
| activo | BOOLEAN | No | DEFAULT true | Un usuario inactivo no puede iniciar sesión. |
| fecha_creacion | TIMESTAMPTZ | No | DEFAULT now() | |

### 4.5 `membresias`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_membresia | INTEGER | No | PK, identity | Identificador. |
| id_socio | INTEGER | No | FK → socios, ON DELETE RESTRICT | Comprador. |
| id_plan | INTEGER | No | FK → planes, ON DELETE RESTRICT | Plan vendido. |
| fecha_inicio | DATE | No | | Primer día de acceso (inclusive). |
| fecha_fin | DATE | No | CHECK (fecha_fin >= fecha_inicio) | Último día de acceso (inclusive). El trigger la calcula y queda congelada. |
| precio_acordado | NUMERIC(12,2) | No | CHECK (precio_acordado > 0) | Precio del plan al momento de la venta. El trigger lo copia y queda congelado. |
| estado | VARCHAR(10) | No | DEFAULT 'activa', CHECK IN ('activa','cancelada') | Solo se almacena la cancelación. Vigente, vencida o futura se calculan. |
| fecha_compra | TIMESTAMPTZ | No | DEFAULT now() | Momento de la venta. |
| fecha_cancelacion | TIMESTAMPTZ | Sí | CHECK ((estado = 'cancelada') = (fecha_cancelacion IS NOT NULL)) | Momento de la cancelación. |

Restricción adicional: `EXCLUDE USING gist (id_socio WITH =, daterange(fecha_inicio, fecha_fin, '[]') WITH &&) WHERE (estado <> 'cancelada')`. Requiere la extensión `btree_gist`.

### 4.6 `pagos`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_pago | INTEGER | No | PK, identity | Identificador. |
| id_membresia | INTEGER | No | FK → membresias, ON DELETE RESTRICT | Membresía pagada. |
| id_usuario_registro | INTEGER | Sí | FK → usuarios, ON DELETE RESTRICT | Quién cobró. Lo toma `sp_vender_membresia` de `app.id_usuario`. Es nulo solo en el histórico del seed. |
| monto | NUMERIC(12,2) | No | CHECK (monto > 0) | Valor recibido. |
| metodo | VARCHAR(15) | No | CHECK IN ('efectivo','tarjeta','transferencia') | Medio de pago. |
| referencia | VARCHAR(60) | Sí | UNIQUE parcial WHERE referencia IS NOT NULL | Número de transacción bancaria. Nulo en efectivo. |
| fecha_pago | TIMESTAMPTZ | No | DEFAULT now() | Momento del pago. |

### 4.7 `instructores`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_instructor | INTEGER | No | PK, identity | Identificador. |
| documento | VARCHAR(20) | No | UNIQUE | |
| nombres | VARCHAR(60) | No | | |
| apellidos | VARCHAR(60) | No | | |
| email | VARCHAR(120) | No | UNIQUE sobre `lower(email)` | |
| especialidad | VARCHAR(80) | Sí | | Texto libre informativo. |
| activo | BOOLEAN | No | DEFAULT true | Un instructor inactivo no recibe clases nuevas (`trg_clases_validar_recursos`, `GY006`). |

### 4.8 `actividades`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_actividad | INTEGER | No | PK, identity | Identificador. |
| nombre | VARCHAR(60) | No | UNIQUE | "Spinning", "Yoga", "Funcional". |
| descripcion | TEXT | Sí | | |
| intensidad | VARCHAR(5) | No | CHECK IN ('baja','media','alta') | Usada en reportes. |

### 4.9 `clases`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_clase | INTEGER | No | PK, identity | Identificador. |
| id_actividad | INTEGER | No | FK → actividades, ON DELETE RESTRICT | Qué se dicta. |
| id_sede | INTEGER | No | FK → sedes, ON DELETE RESTRICT | Dónde. |
| id_instructor | INTEGER | No | FK → instructores, ON DELETE RESTRICT | Quién. |
| inicio | TIMESTAMPTZ | No | | Hora de inicio. |
| fin | TIMESTAMPTZ | No | CHECK (fin > inicio AND fin - inicio <= INTERVAL '4 hours') | Hora de fin. |
| cupo_maximo | SMALLINT | No | CHECK (cupo_maximo BETWEEN 1 AND 200) | Cupos ofrecidos. No puede bajar por debajo de las reservas activas (`trg_clases_validar_cupo`). |
| estado | VARCHAR(12) | No | DEFAULT 'programada', CHECK IN ('programada','cancelada') | "Finalizada" se deduce de `fin < now()`. |
| motivo_cancelacion | VARCHAR(200) | Sí | CHECK ((estado = 'cancelada') = (motivo_cancelacion IS NOT NULL)) | Obligatorio si y solo si la clase está cancelada. |

Restricción adicional: `EXCLUDE USING gist (id_instructor WITH =, tstzrange(inicio, fin, '[)') WITH &&) WHERE (estado = 'programada')`.

### 4.10 `reservas`

| Columna | Tipo | Nulo | Restricciones / default | Descripción |
|---|---|---|---|---|
| id_reserva | INTEGER | No | PK, identity | Identificador. |
| id_socio | INTEGER | No | FK → socios, ON DELETE RESTRICT | Quién reserva. |
| id_clase | INTEGER | No | FK → clases, ON DELETE RESTRICT | Qué clase. |
| estado | VARCHAR(12) | No | DEFAULT 'confirmada', CHECK IN ('confirmada','cancelada','asistio','no_asistio') | Ciclo de vida (R15). |
| fecha_reserva | TIMESTAMPTZ | No | DEFAULT now() | Momento de la reserva. |
| fecha_cancelacion | TIMESTAMPTZ | Sí | CHECK ((estado = 'cancelada') = (fecha_cancelacion IS NOT NULL)) | La asigna el trigger al cancelar. |

Restricción adicional: índice único parcial `uq_reservas_socio_clase_activa ON reservas (id_socio, id_clase) WHERE estado <> 'cancelada'`.

### 4.11 Comportamiento ante eliminaciones

Todas las FK usan `ON DELETE RESTRICT`. No hay `CASCADE`, por estas razones:

- Membresías, pagos, reservas y usuarios son historia contable, operativa o de auditoría.
- Las "eliminaciones" de negocio se hacen así:
  - Catálogos, socios y usuarios: baja lógica (`activo` / `activa` en false).
  - Clases: `sp_cancelar_clase`.
  - Membresías: `sp_cancelar_membresia`.
  - Reservas: cambio de estado.
- Un `DELETE` físico solo prospera sobre filas sin referencias, y solo `admin` tiene privilegio `DELETE` sobre catálogos. En otro caso falla con `23503` y la API responde 409.

### 4.12 Índices de apoyo previstos

- `membresias (id_socio)`: lo cubre el índice GiST de la exclusión.
- `pagos (id_membresia)` y `pagos (id_usuario_registro)`.
- `clases (inicio)` y `clases (id_sede, inicio)`.
- `reservas (id_clase) WHERE estado <> 'cancelada'`.
- `reservas (id_socio)`.
- `usuarios (lower(login))`: es el índice único.

---

## 5. Reglas de negocio verificables

Cada regla indica quién la garantiza y cómo se verifica. Los códigos de error están en la sección 6.5.

### Membresías y valores históricos

**R01. Precio congelado.** Al crear una membresía, `precio_acordado` toma el valor de `planes.precio` en ese instante. Lo garantiza `trg_membresias_condiciones`, que ignora cualquier valor que envíe el cliente. Si después cambia el precio del plan, las membresías existentes no cambian.
- *Ejemplo:* el plan Mensual cuesta 120.000. Ana compra el 10-ene-2026. El 1-feb el administrador lo sube a 135.000. La membresía de Ana sigue en 120.000 y los ingresos de enero suman 120.000. Una compra del 2-feb queda en 135.000.

**R02. Duración congelada.** `fecha_fin = fecha_inicio + planes.duracion_dias - 1`, calculada al insertar con la duración vigente en ese momento. Ambos extremos son inclusivos.
- *Ejemplo:* plan de 30 días desde el 10-ene-2026 da `fecha_fin` = 08-feb-2026. Si el plan Trimestral pasa luego de 90 a 84 días, las membresías ya vendidas conservan su `fecha_fin`.

**R03. Condiciones inmutables.** No se pueden modificar `id_socio`, `id_plan`, `fecha_inicio`, `fecha_fin` ni `precio_acordado` (`GY007`). El único cambio permitido es `estado` de `'activa'` a `'cancelada'`, y el trigger asigna `fecha_cancelacion`. No se puede volver de `'cancelada'` a `'activa'` (`GY007`).

**R04. Sin solapamiento de membresías.** Un socio no puede tener dos membresías no canceladas cuyos rangos `[fecha_inicio, fecha_fin]` se crucen (`23P01`).
- *Ejemplo:* si Bruno tiene membresía del 1 al 30 de marzo y renueva el 25 de marzo, la nueva empieza el 31 de marzo. `sp_vender_membresia` lo hace automáticamente cuando `p_fecha_inicio` es NULL.

**R05. Venta solo a socios y planes activos.** Si el socio o el plan están inactivos, la venta se rechaza (`GY006`).

**R06. Venta y pago atómicos.** `sp_vender_membresia` inserta la membresía y un pago por exactamente `precio_acordado` en la misma transacción. Si el pago falla, no queda ninguna membresía.
- *Verificación:* llamar con `p_metodo_pago = 'cheque'` y comprobar que el conteo de `membresias` no cambió.

**R07. Definición de vigencia.** Una membresía está vigente en la fecha F si y solo si `estado = 'activa'` y `fecha_inicio <= F <= fecha_fin`. La única implementación es `fn_membresia_vigente`.

**R08. Cancelación de membresía.** `sp_cancelar_membresia` marca la membresía como cancelada. En la misma transacción cancela las reservas confirmadas del socio en clases programadas futuras cuya fecha ya no queda cubierta por otra membresía vigente (D4).
- *Ejemplo:* Bruno tiene membresía de marzo y renovación de abril, con reservas el 28-mar y el 3-abr. Si se cancela la de marzo, solo se cancela la reserva del 28-mar.

### Clases y reservas

**R09. Instructor sin choques.** Un instructor no puede tener dos clases programadas cuyos horarios se crucen (`23P01`). Los rangos son `[inicio, fin)`, así que una clase de 7:00 a 8:00 y otra de 8:00 a 9:00 son compatibles.

**R10. Cupo nunca excedido, ni con concurrencia.** Las reservas que ocupan cupo son las que están en estado `confirmada`, `asistio` o `no_asistio`. Para toda clase, ese conteo es menor o igual a `cupo_maximo` (`GY001`).
- *Ejemplo:* una clase con cupo 20 tiene 19 reservas y llegan dos solicitudes simultáneas. El trigger bloquea la fila de la clase con `FOR UPDATE` antes de contar. La segunda espera, ve 20 y falla con `GY001`.

**R11. El cupo no baja por debajo de lo ocupado.** `UPDATE clases SET cupo_maximo = N` falla si N es menor que las reservas que ocupan cupo (`GY003`). Lo garantiza `trg_clases_validar_cupo` (D7).

**R12. Vigencia en la fecha de la clase, no en la fecha de la reserva.** Para reservar se exige membresía vigente (R07) en `(inicio AT TIME ZONE 'America/Bogota')::date` (`GY002`).
- *Ejemplo:* la membresía de Carla vence el 31-mar. El 30-mar intenta reservar una clase del 1-abr y se rechaza, salvo que ya tenga una renovación que empiece el 1-abr.

**R13. Solo se reservan clases futuras y programadas** (`GY003`).

**R14. Una reserva activa por socio y clase** (`23505`). Si cancela y vuelve a reservar, se crea una fila nueva y la cancelada se conserva como historia.

**R15. El socio no puede estar en dos clases a la vez.** No puede tener reservas no canceladas en dos clases programadas que se crucen, aunque sean de sedes distintas (`GY004`).

**R16. Socio activo.** Un socio con `activo = false` no puede reservar (`GY006`).

**R17. Transiciones de una reserva.** Las valida `trg_reservas_validar` (`GY003`). La sección 7 añade además quién puede hacer cada una.

| De | A | Condición de negocio | Quién |
|---|---|---|---|
| (nueva) | confirmada | R10 a R16 | admin, recepción, cliente (solo para sí) |
| confirmada | cancelada | Antes de `clases.inicio` (D3) | admin, recepción, cliente (solo las suyas) |
| confirmada | asistio / no_asistio | Desde `clases.inicio`, clase no cancelada | admin, recepción |
| asistio | no_asistio (y viceversa) | Corrección | admin, recepción |
| cancelada | cualquiera | Prohibido. Es estado final. | nadie |

**R18. Cancelación de clase atómica.** `sp_cancelar_clase` marca la clase como cancelada con motivo y cancela todas sus reservas confirmadas en la misma transacción. Solo aplica a clases programadas que no han iniciado (`GY003`).

**R19. Historia no borrable.** No se eliminan filas con historia (FK `RESTRICT`, `23503`).

**R20. Hora local.** Las fechas de calendario se calculan en `America/Bogota`, sin depender de la sesión.

### Usuarios y acceso (detalle en la sección 7)

**R21. Autenticación.** El login no distingue mayúsculas. La contraseña se verifica con `crypt(p_password, password_hash) = password_hash`. Un usuario inactivo no entra. `fn_autenticar` devuelve cero filas ante cualquier fallo (login inexistente, contraseña errónea, usuario inactivo), sin decir cuál fue, y la API responde 401.

**R22. Coherencia usuario-socio.** `rol = 'cliente'` exige `id_socio`, y los demás roles lo prohíben (`23514`). Un socio tiene como máximo un usuario (`23505`). Las contraseñas tienen entre 8 y 72 caracteres y como máximo 72 bytes, que es el límite de bcrypt (`23514`).

**R23. Cierre por defecto (fail-closed).** El rol de conexión `gym_api` no tiene privilegios sobre tablas. Si la API olvida el `SET LOCAL ROLE`, toda operación de datos falla con `42501`. Si un cliente no tiene `app.id_socio` definido, las políticas RLS no le devuelven ninguna fila.

**R24. Aislamiento del cliente.** Con el rol `gym_cliente`, las tablas `socios`, `membresias`, `pagos` y `reservas` muestran solo las filas de `app.id_socio`. Consultar datos de otro socio devuelve **cero filas, no un error** (la API responde 404 en recursos por id). Así no se revela si el recurso existe.

**R25. El cliente solo actúa sobre sí mismo.**
- `sp_reservar_clase` con un `p_id_socio` distinto al de la sesión falla con `GY008` (403).
- Un INSERT directo de una reserva a nombre de otro socio falla con `42501` (403).
- Un UPDATE sobre una reserva ajena **no** da error: RLS la oculta, el UPDATE afecta 0 filas y la API responde 404, igual que en D15.
- Sobre sus propias reservas, un cliente solo puede cambiar el estado a `cancelada`. Marcar `asistio` o `no_asistio` falla con `42501` (403).
- Los triggers BEFORE se ejecutan antes que el `WITH CHECK` de RLS. Por eso `trg_reservas_validar` repite al inicio la regla de RLS del cliente: así un cliente obtiene `42501` y no un error de negocio del trigger.

**R26. El dinero entra solo por procedimiento.** Ningún rol de aplicación tiene `INSERT` directo sobre `membresias` ni `pagos`. Las ventas pasan por `sp_vender_membresia`, que solo pueden ejecutar `admin` y `recepcion`. Nadie tiene `UPDATE` ni `DELETE` sobre `pagos`.

**R27. Cambios de precio y catálogos solo por admin.** `UPDATE planes` desde `recepcion` o `cliente` falla con `42501` (403).

**R28. Registro público de clientes.** Cualquiera puede crear su cuenta sin sesión. `sp_registrar_cliente` inserta el socio y llama a `sp_crear_usuario` con rol `cliente` **en la misma transacción**: si falla cualquiera de los dos (login inválido o repetido, contraseña fuera de 8 a 72, documento o email repetido, email inválido) no queda nada (`23514`/`23505`). El rol es fijo; nadie se registra como admin o recepción (la API rechaza campos extra con 422). La cuenta nace sin membresía, así que reservar da `GY002` hasta que recepción cobre un plan. Lo ejecuta solo `gym_api`, sin `SET ROLE`, igual que `fn_autenticar`.

**R29. Avisos de cambios en tiempo real.** Todo INSERT, UPDATE o DELETE en `reservas`, `clases`, `membresias`, `pagos`, `planes`, `socios` y `usuarios` publica `pg_notify('gym_cambios', '{"tabla", "op", "id_clase"}')`. PostgreSQL entrega el aviso **solo al confirmar** la transacción, así que un `ROLLBACK` no avisa. El aviso no lleva datos personales: cada pantalla vuelve a consultar con su rol y RLS.

---

## 6. Objetos programables

Las funciones de trigger (`RETURNS trigger`) y las funciones auxiliares de sesión no cuentan como las "dos funciones" del requisito.

Todo objeto `SECURITY DEFINER` cumple tres condiciones:
- Pertenece a `gym_owner`.
- Declara `SET search_path = public, pg_temp`.
- Tiene `EXECUTE` revocado a `PUBLIC` y concedido solo a los roles indicados.

### 6.1 Funciones

#### `fn_membresia_vigente`

```
fn_membresia_vigente(p_id_socio INTEGER, p_fecha DATE DEFAULT (now() AT TIME ZONE 'America/Bogota')::date)
RETURNS INTEGER          -- id_membresia vigente o NULL
STABLE, SECURITY INVOKER
```

- **Necesidad:** R07 se usa en el trigger de reservas, en `sp_cancelar_membresia`, en la vista de membresías y en la API ("¿puede reservar el día X?"). Si se escribe una sola vez, la definición de "vigente" no se puede desincronizar.
- **Fecha por defecto:** es el día actual en `America/Bogota`, no el `CURRENT_DATE` de la sesión (R20).
- **Seguridad:** es INVOKER a propósito. Un cliente que pregunte por otro socio recibe NULL porque RLS oculta la fila. Cuando la llama un trigger `SECURITY DEFINER`, ve todas las filas.
- **Errores:** no lanza errores.
- **Uso:** `SELECT fn_membresia_vigente(7, DATE '2026-04-01');` devuelve `15`.

#### `fn_cupos_disponibles`

```
fn_cupos_disponibles(p_id_clase INTEGER)
RETURNS INTEGER          -- cupo_maximo - reservas que ocupan cupo; 0 si la clase está cancelada
STABLE, SECURITY DEFINER
```

- **Necesidad:** la recepción y los clientes necesitan saber si quedan cupos antes de reservar. Centraliza qué estados ocupan cupo (R10).
- **Seguridad:** es DEFINER porque un cliente solo ve sus reservas por RLS; con INVOKER vería cupos falsos. Solo devuelve un número, no expone datos personales.
- **Errores:** `GY005` si la clase no existe.
- **Uso:** `SELECT fn_cupos_disponibles(42);` devuelve `1`.

#### `fn_autenticar`

```
fn_autenticar(p_login VARCHAR(40), p_password TEXT)
RETURNS TABLE (id_usuario INTEGER, rol VARCHAR(10), id_socio INTEGER)   -- 0 filas si falla
STABLE, SECURITY DEFINER
EXECUTE: solo gym_api
```

- **Necesidad:** la API debe validar credenciales sin poder leer `password_hash`. La comparación bcrypt ocurre dentro de la base y la API recibe solo la identidad y el rol para emitir su token.
- **Errores:** no lanza errores; cero filas significa credenciales inválidas (401). Para un login inexistente, compara contra un hash ficticio para que el tiempo de respuesta sea igual.
- **Uso:** `SELECT * FROM fn_autenticar('ana', 'ana12345');` devuelve `(3, 'cliente', 1)`.

#### Funciones auxiliares de sesión (no cuentan para el requisito)

`fn_id_socio_sesion() RETURNS INTEGER` y `fn_id_usuario_sesion() RETURNS INTEGER`, ambas STABLE.

- Devuelven `NULLIF(current_setting('app.id_socio' | 'app.id_usuario', true), '')::int`.
- Las usan las políticas RLS y los procedimientos.
- `EXECUTE` para los tres roles.

### 6.2 Procedimientos almacenados

Política transaccional (D8): los procedimientos no hacen `COMMIT` interno. Un `CALL` es atómico. La API ejecuta cada petición en `with conn.transaction():` (psycopg 3), en `READ COMMITTED`.

#### `sp_vender_membresia`

```
sp_vender_membresia(
    p_id_socio      INTEGER,
    p_id_plan       INTEGER,
    p_metodo_pago   VARCHAR(15),
    p_referencia    VARCHAR(60),    -- NULL permitido
    p_fecha_inicio  DATE,           -- NULL = hoy, o el día siguiente al fin de la última membresía activa
    OUT p_id_membresia INTEGER
)
SECURITY DEFINER; EXECUTE: gym_admin, gym_recepcion
```

- **Necesidad:** vender implica dos inserciones que deben ocurrir juntas y calcular la fecha de renovación. Es la única vía de entrada de dinero (R26), así que la recepción "cobra" sin tener INSERT directo sobre `pagos`. Garantiza R04, R05 y R06.
- **Pasos:**
  0. Exigir que `app.id_usuario` esté definido (D19). Sin él, falla con `42501` incluso para admin y recepción. La API siempre lo fija.
  1. Validar que el socio y el plan existen (`GY005`) y están activos (`GY006`).
  2. Resolver la fecha de inicio: `GREATEST(hoy, max(fecha_fin) + 1)` sobre las membresías activas del socio. Si la última ya venció, la renovación empieza hoy.
  3. Insertar la membresía. El trigger fija el precio y `fecha_fin`.
  4. Insertar el pago con `monto = precio_acordado` e `id_usuario_registro = fn_id_usuario_sesion()`.
- **Errores:** `GY005`, `GY006`, `23P01`, `23514`, `23505`, y `42501` si lo llama un cliente o si falta `app.id_usuario`.
- **Uso:** `CALL sp_vender_membresia(3, 1, 'efectivo', NULL, NULL, NULL);` devuelve `p_id_membresia = 16`.

#### `sp_reservar_clase`

```
sp_reservar_clase(
    p_id_socio  INTEGER,
    p_id_clase  INTEGER,
    OUT p_id_reserva INTEGER
)
SECURITY INVOKER; EXECUTE: gym_admin, gym_recepcion, gym_cliente
```

- **Necesidad:** es el punto de entrada único para reservar, con errores claros y el id de retorno.
- **Pasos:**
  1. Si `current_user = 'gym_cliente'`, exigir `p_id_socio = fn_id_socio_sesion()`. Si no coincide o la sesión no tiene socio, falla con `GY008`.
  2. Validar que el socio y la clase existen (`GY005`).
  3. Insertar.
- **Seguridad:** las reglas de cupo, vigencia y solapamiento las aplica `trg_reservas_validar`. La política RLS de INSERT actúa como respaldo si alguien salta el procedimiento.
- **Errores:** `GY008`, `GY005`, más los del trigger (`GY001`, `GY002`, `GY003`, `GY004`, `GY006`, `23505`).
- **Uso:** como Ana (cliente): `CALL sp_reservar_clase(1, 42, NULL);` devuelve `p_id_reserva = 311`.

#### `sp_cancelar_clase`

```
sp_cancelar_clase(p_id_clase INTEGER, p_motivo VARCHAR(200), OUT p_reservas_canceladas INTEGER)
SECURITY INVOKER; EXECUTE: gym_admin
```

- **Necesidad:** cuando un instructor falta, hay que cancelar la clase y liberar a todos los inscritos de una vez (R18).
- **Pasos:**
  1. Bloquear la clase con `FOR UPDATE`.
  2. Validar que existe (`GY005`), que está programada y que no ha iniciado (`GY003`), y que el motivo no está vacío (`23514`).
  3. Actualizar la clase.
  4. Cancelar sus reservas confirmadas.
  5. Devolver el conteo.
- **Uso:** `CALL sp_cancelar_clase(42, 'Instructor incapacitado', NULL);` devuelve `3`.

#### `sp_cancelar_membresia` (D4)

```
sp_cancelar_membresia(p_id_membresia INTEGER, OUT p_reservas_canceladas INTEGER)
SECURITY INVOKER; EXECUTE: gym_admin
```

- **Necesidad:** cancelar una membresía sin liberar las reservas que dependían de ella dejaría socios ocupando cupo sin derecho (R08).
- **Pasos:**
  1. Bloquear la membresía.
  2. Validar que existe (`GY005`) y está activa (`GY003`).
  3. Cambiarla a cancelada.
  4. Cancelar las reservas confirmadas del socio en clases futuras cuya fecha ya no cubra `fn_membresia_vigente`.
  5. Devolver el conteo.
- **Uso:** `CALL sp_cancelar_membresia(15, NULL);` devuelve `2`.

#### `sp_crear_usuario`

```
sp_crear_usuario(p_login VARCHAR(40), p_password TEXT, p_rol VARCHAR(10), p_id_socio INTEGER, OUT p_id_usuario INTEGER)
SECURITY DEFINER; EXECUTE: gym_admin
```

- **Necesidad:** el hash bcrypt se genera en la base (`crypt` + `gen_salt('bf', 10)`). Ni siquiera el admin tiene `INSERT` directo ni puede leer `password_hash`.
- **Errores:** `23514` (contraseña fuera de 8 a 72 caracteres o de más de 72 bytes, rol inválido, incoherencia rol/socio), `23505` (login o socio ya con usuario), `GY005` (socio inexistente).
- **Uso:** `CALL sp_crear_usuario('ana', 'ana12345', 'cliente', 1, NULL);`

#### `sp_registrar_cliente`

```
sp_registrar_cliente(p_documento, p_nombres, p_apellidos, p_email, p_telefono VARCHAR, p_login VARCHAR, p_password TEXT,
                     OUT p_id_socio INTEGER, OUT p_id_usuario INTEGER)
SECURITY DEFINER; EXECUTE: gym_api
```

- **Necesidad:** registro público (R28). `gym_api` no tiene `INSERT` sobre `socios` ni EXECUTE sobre `sp_crear_usuario`; este procedimiento es la única puerta, y solo crea clientes.
- **Pasos:** recorta espacios, inserta el socio (`teléfono` vacío pasa a NULL) y llama a `sp_crear_usuario(..., 'cliente', id_socio)`. Sin COMMIT interno (D8): un fallo revierte ambos.
- **Errores:** `23505` (documento, email o login repetidos), `23514` (formato de login o email, contraseña de 8 a 72).
- **Uso:** `CALL sp_registrar_cliente('1012345678', 'Diego', 'Rojas', 'diego@correo.com', NULL, 'diego', 'diego12345', NULL, NULL);`

### 6.3 Vistas

#### `vw_ocupacion_clases` (combina 5 tablas)

- **Tablas:** `clases`, `actividades`, `sedes`, `instructores` y `reservas` (agregada).
- **Columnas:** `id_clase`, `actividad`, `intensidad`, `sede`, `ciudad`, `instructor`, `inicio`, `fin`, `estado`, `cupo_maximo`, `reservas_activas`, `asistentes`, `cupos_disponibles` y `porcentaje_ocupacion` (NUMERIC(5,1)).
- **Seguridad:** usa `security_invoker = off` **a propósito**. La vista pertenece a `gym_owner`, así que agrega todas las reservas aunque quien consulte sea un cliente. Solo expone conteos y el nombre del instructor; no muestra datos personales de socios ni documento o email de instructores. Con `security_invoker = on`, el cliente vería ocupación falsa (solo sus reservas).
- **Necesidad:** listar clases con cupo, la agenda de cada instructor y la ocupación por franja y sede. Evita repetir en la API un JOIN de cinco tablas con agregación.
- **Uso:** `SELECT actividad, sede, inicio, cupos_disponibles FROM vw_ocupacion_clases WHERE estado = 'programada' AND inicio > now() AND cupos_disponibles > 0 ORDER BY inicio;`

#### `vw_membresias_estado` (combina 4 tablas)

- **Tablas:** `membresias`, `socios`, `planes` y `pagos` (agregada).
- **Columnas:** `id_membresia`, `id_socio`, `socio`, `documento`, `plan`, `precio_acordado`, `precio_actual_plan`, `fecha_inicio`, `fecha_fin`, `duracion_dias`, `estado_calculado`, `dias_restantes`, `total_pagado` y `saldo_pendiente`.
- **`dias_restantes`:** `fecha_fin − hoy` (hoy en `America/Bogota`). Vale 0 si la membresía está vencida o cancelada.
- **Valores de `estado_calculado`:** `cancelada`, `futura`, `vigente`, `por_vencer` (vigente con `dias_restantes ≤ 7`) y `vencida`.
- **Seguridad:** usa `security_invoker = on`. Contiene datos personales y de dinero, así que respeta RLS: recepción y admin ven todas las filas y el cliente solo las suyas. Es el **estado de cuenta** del requisito.
- **Necesidad:** saber si un socio puede entrar, cuándo debe renovar y cuánto pagó. Al mostrar `precio_acordado` junto a `precio_actual_plan`, hace visible R01.
- **Uso:** `SELECT socio, plan, fecha_fin, dias_restantes FROM vw_membresias_estado WHERE estado_calculado = 'por_vencer' ORDER BY fecha_fin;`

### 6.4 Triggers

#### `trg_membresias_condiciones`

- **Definición:** `BEFORE INSERT OR UPDATE ON membresias FOR EACH ROW`, con `fn_trg_membresias_condiciones()` (INVOKER).
- **Necesidad:** garantiza R01, R02 y R03 por cualquier vía de entrada.
- **En INSERT:**
  - Lee el plan (`GY005` si no existe, `GY006` si está inactivo).
  - Fija `precio_acordado` y `fecha_fin`.
- **En UPDATE:**
  - Rechaza cambios en las condiciones congeladas y la reactivación (`GY007`).
  - Al cancelar, asigna `fecha_cancelacion`.
- **Uso:** como admin, `UPDATE membresias SET estado = 'activa' WHERE id_membresia = <una cancelada>;` falla con `GY007`.
- **Privilegios por delante:** admin solo tiene `UPDATE (estado)` sobre `membresias`. Por eso, desde la aplicación, cambiar `precio_acordado` falla antes con `42501`. El bloqueo `GY007` sobre las columnas congeladas protege el resto de las vías, como el dueño o los scripts.

#### `trg_reservas_validar`

- **Definición:** `BEFORE INSERT OR UPDATE OF estado ON reservas FOR EACH ROW`, con `fn_trg_reservas_validar()`, **SECURITY DEFINER**.
- **Necesidad:** es el guardián del recurso compartido (el cupo). Ninguna restricción declarativa puede contar filas ni consultar la membresía, y la regla debe valer aunque se salte el procedimiento.
- **Por qué es DEFINER:**
  - Bajo RLS, un cliente contaría solo sus propias reservas y el cupo quedaría sin control.
  - `SELECT ... FOR UPDATE` sobre `clases` exige privilegio `UPDATE` en `clases`, y el cliente no lo tiene ni debe tenerlo.
- **Primera comprobación (INSERT y UPDATE):** si quien ejecuta es `gym_cliente`, repite la regla de RLS: la fila debe ser de `fn_id_socio_sesion()` y, en UPDATE, el nuevo estado solo puede ser `cancelada`. Si no se cumple, falla con `42501`. Esto es necesario porque los triggers BEFORE corren antes del `WITH CHECK` de RLS.
- **Orden de validación en INSERT:**
  1. `FOR UPDATE` sobre la clase (`GY005`).
  2. El estado es `confirmada` (`GY003`).
  3. La clase es programada y futura (`GY003`).
  4. El socio está activo (`GY006`).
  5. No hay duplicado (`23505`).
  6. Hay membresía vigente en la fecha de la clase (`GY002`).
  7. No se cruza con otra reserva del socio (`GY004`).
  8. Hay cupo (`GY001`).
- **En UPDATE:** valida las transiciones de R17 y asigna `fecha_cancelacion`.
- **Quién hace cada transición:** no lo decide el trigger, sino los GRANT y RLS (sección 7).
- **Nota:** en `READ COMMITTED`, el `COUNT` posterior al `FOR UPDATE` ve la reserva ya confirmada por la transacción que tenía el bloqueo. No usar `REPEATABLE READ`.
- **Uso:** `INSERT INTO reservas (id_socio, id_clase) VALUES (9, 42);` sobre una clase llena falla con `GY001`.

#### `trg_clases_validar_cupo` (D7)

- **Definición:** `BEFORE UPDATE OF cupo_maximo ON clases FOR EACH ROW`, con `fn_trg_clases_validar_cupo()`, SECURITY DEFINER.
- **Necesidad:** cierra el hueco de R11, que ninguna restricción declarativa cubre. Es DEFINER para que el conteo sea global sin importar quién actualiza.
- **Concurrencia:** el UPDATE ya bloquea la fila de la clase, lo que lo serializa con `trg_reservas_validar`.
- **Uso:** `UPDATE clases SET cupo_maximo = 1 WHERE id_clase = 42;` con 3 reservas activas falla con `GY003`.

#### `trg_clases_validar_recursos` (trigger adicional)

- **Definición:** `BEFORE INSERT OR UPDATE ON clases FOR EACH ROW`.
- **Necesidad:** hace cumplir las reglas de 4.1 y 4.7: una sede o un instructor inactivos no reciben clases nuevas. Un CHECK no puede consultar otra tabla, así que hace falta un trigger.
- **Comportamiento:** falla con `GY006` si `id_sede` apunta a una sede con `activa = false` o si `id_instructor` apunta a un instructor con `activo = false`.
- **Uso:** `INSERT INTO clases (...)` con un instructor inactivo falla con `GY006`.

#### `trg_<tabla>_notificar` (avisos en vivo, R29)

- **Definición:** `AFTER INSERT OR UPDATE OR DELETE ... FOR EACH ROW` en `reservas`, `clases`, `membresias`, `pagos`, `planes`, `socios` y `usuarios`, todos con `fn_trg_notificar_cambio()` (INVOKER).
- **Comportamiento:** `pg_notify('gym_cambios', json)` con `tabla`, `op` e `id_clase` (si la fila lo tiene). PostgreSQL agrupa avisos idénticos dentro de una transacción y los entrega al confirmar.
- **Consumo:** la API abre una conexión aparte con `LISTEN gym_cambios` (no requiere privilegios) y reenvía cada aviso por `GET /eventos` (Server-Sent Events, con token). La interfaz web repinta la vista abierta.
- **Uso:** en una sesión `LISTEN gym_cambios;` y en otra `CALL sp_reservar_clase(...)`: la primera recibe `{"tabla" : "reservas", "op" : "INSERT", "id_clase" : 290}`.

### 6.5 Catálogo de errores (contrato para la API y QA)

Los errores se lanzan con `RAISE EXCEPTION ... USING ERRCODE = '<código>'` y un mensaje en español. La API traduce el SQLSTATE a un código HTTP.

| SQLSTATE | Significado | HTTP |
|---|---|---|
| (0 filas en `fn_autenticar`) | Credenciales inválidas o usuario inactivo | 401 |
| GY001 | La clase no tiene cupos disponibles. | 409 |
| GY002 | El socio no tiene membresía vigente en la fecha de la clase. | 409 |
| GY003 | Operación no permitida en el estado actual (clase cancelada o iniciada, transición inválida, membresía no activa, cupo menor que lo ocupado). | 409 |
| GY004 | El socio ya tiene una reserva en una clase que se cruza en horario. | 409 |
| GY005 | El recurso referenciado no existe (o no es visible para el rol). | 404 |
| GY006 | Socio, plan, sede o instructor inactivo. | 409 |
| GY007 | Intento de modificar condiciones congeladas de una membresía. | 409 |
| GY008 | Un cliente intenta operar en nombre de otro socio. | 403 |
| 42501 | Permiso denegado: falta GRANT, el `WITH CHECK` de RLS (o su réplica en `trg_reservas_validar`) rechaza la fila, o falta `app.id_usuario` en `sp_vender_membresia`. Un UPDATE sobre filas que RLS oculta no da error: afecta 0 filas y la API responde 404. | 403 |
| 23505 | Duplicado (reserva activa, documento, email, login, referencia de pago). | 409 |
| 23P01 | Solapamiento (membresías del socio, clases del instructor). | 409 |
| 23503 | Violación de FK. | 409 / 404 |
| 23514 | Violación de CHECK (dominio, contraseña, coherencia rol/socio). | 422 |

---

## 7. Seguridad: usuarios, roles y permisos

### 7.1 Arquitectura

```
Cliente HTTP ──token──▶ FastAPI ──conexión como gym_api──▶ PostgreSQL
                         │
                         └─ por petición:  BEGIN;
                                           SET LOCAL ROLE gym_<rol>;
                                           SELECT set_config('app.id_usuario', $1, true),
                                                  set_config('app.id_socio',  $2, true);   -- '' si no es cliente
                                           ... operaciones ...
                                           COMMIT;
```

| Rol PostgreSQL | Tipo | Propósito |
|---|---|---|
| `gym_owner` | NOLOGIN | Dueño de tablas, vistas y funciones. No se usa en tiempo de ejecución. Las funciones SECURITY DEFINER corren como él. |
| `gym_admin` | NOLOGIN | Privilegios del rol `admin`. |
| `gym_recepcion` | NOLOGIN | Privilegios del rol `recepcion`. |
| `gym_cliente` | NOLOGIN | Privilegios del rol `cliente`. |
| `gym_api` | LOGIN | Único usuario de conexión de la API. Su contraseña viene de una variable de entorno de Docker y la fija `01_gym_api_password.sh`; no está escrita en los scripts SQL. |

Detalles que el implementador debe respetar:

1. **`gym_api` no hereda privilegios.** La membresía se concede con `GRANT gym_admin, gym_recepcion, gym_cliente TO gym_api WITH INHERIT FALSE, SET TRUE` (sintaxis de PG16). Sin `SET ROLE` no puede hacer nada (R23). Sus únicos privilegios propios son `CONNECT`, `USAGE` en el esquema y `EXECUTE` sobre `fn_autenticar`.
2. **`SET LOCAL ROLE` y `set_config(..., true)`** duran solo la transacción, así que son seguros con un pool de conexiones. El nombre del rol no se puede pasar como parámetro. La API lo elige de una lista fija (`{'admin': 'gym_admin', ...}`), nunca lo interpola desde la entrada del usuario.
3. **El dueño no se usa en ejecución.** Las tablas tienen RLS habilitado pero **no** `FORCE ROW LEVEL SECURITY`. Así, las funciones DEFINER (que corren como `gym_owner`) ven todas las filas, que es lo que necesitan para contar cupos.
4. **Se revoca `EXECUTE` a `PUBLIC`** en todas las funciones y procedimientos (PostgreSQL lo concede por defecto). Luego se concede rol por rol.
5. **Extensiones:** `pgcrypto` y `btree_gist`, creadas antes de cambiar al rol `gym_owner`.

### 7.2 Matriz rol × operación

| Operación | admin | recepcion | cliente | Mecanismo |
|---|:-:|:-:|:-:|---|
| Iniciar sesión | sí | sí | sí | `fn_autenticar` (vía `gym_api`) |
| Ver sedes, planes, actividades, clases | sí | sí | sí | SELECT |
| Ver ocupación de clases | sí | sí | sí | `vw_ocupacion_clases`, `fn_cupos_disponibles` |
| CRUD sedes, actividades, instructores | sí | solo ver instructores | no | GRANT |
| Crear o editar planes y **cambiar precios** | sí | no | no | GRANT (R27) |
| Programar clases y ajustar cupo | sí | no | no | GRANT + `trg_clases_validar_cupo` + `trg_clases_validar_recursos` |
| Cancelar clase | sí | no | no | `sp_cancelar_clase` |
| Registrar y editar socios | sí | sí | no | GRANT (sin DELETE para recepción) |
| Ver datos de socios | todos | todos | solo el suyo | RLS |
| **Cobrar**: vender membresía con su pago | sí | sí | no | `sp_vender_membresia` (R26) |
| Cancelar membresía | sí | no | no | `sp_cancelar_membresia` |
| **Ver estado de cuenta** (membresías y pagos) | todos | todos | solo el suyo | `vw_membresias_estado` + `pagos` con RLS |
| Reservar | para cualquiera | para cualquiera | solo para sí | `sp_reservar_clase` (GY008) + RLS |
| Cancelar reserva | cualquiera | cualquiera | solo las suyas (sobre una ajena: 0 filas → 404) | UPDATE(estado) + RLS |
| Marcar asistencia | sí | sí | no (42501) | RLS WITH CHECK del cliente solo admite `cancelada`; `trg_reservas_validar` repite esta regla al inicio |
| Ver reservas | todas | todas | solo las suyas | RLS |
| Crear usuarios, activar o desactivar | sí | no | no | `sp_crear_usuario`, UPDATE(activo) |
| Crear su propia cuenta de cliente (sin sesión) | — | — | — | `sp_registrar_cliente`, ejecutado por `gym_api` (R28) |
| Recibir avisos en vivo (`GET /eventos`) | sí | sí | sí | `LISTEN gym_cambios`; el aviso no trae datos (R29) |
| Ver usuarios (sin `password_hash`) | sí | no | no | GRANT por columnas |

### 7.3 Privilegios por objeto (GRANT)

S = SELECT, I = INSERT, U = UPDATE, D = DELETE. Entre paréntesis, las columnas.

| Objeto | gym_admin | gym_recepcion | gym_cliente |
|---|---|---|---|
| sedes, actividades | S I U D | S | S |
| planes | S I U D | S | S |
| instructores | S I U D | S | — |
| clases | S I U D | S | S |
| socios | S I U D | S I U | S |
| usuarios | S (todas menos `password_hash`), U (activo) | — | — |
| membresias | S | S | S |
| pagos | S | S | S |
| reservas | S, I (id_socio, id_clase), U (estado) | S, I (id_socio, id_clase), U (estado) | S, I (id_socio, id_clase), U (estado) |
| vw_ocupacion_clases | S | S | S |
| vw_membresias_estado | S | S | S |
| fn_membresia_vigente, fn_cupos_disponibles, fn_id_*_sesion | EXECUTE | EXECUTE | EXECUTE |
| sp_reservar_clase | EXECUTE | EXECUTE | EXECUTE |
| sp_vender_membresia | EXECUTE | EXECUTE | — |
| sp_cancelar_clase, sp_cancelar_membresia, sp_crear_usuario | EXECUTE | — | — |
| fn_autenticar, sp_registrar_cliente | — | — | — (solo `gym_api`) |

`sp_cancelar_membresia` es INVOKER y actualiza `membresias.estado`. Por eso `gym_admin` necesita además `U (estado)` en `membresias`. El trigger impide tocar cualquier otra columna.

### 7.4 Row Level Security

RLS está habilitado en `socios`, `membresias`, `pagos` y `reservas`. Las políticas son permisivas.

| Tabla | Política | Comando | Roles | Condición |
|---|---|---|---|---|
| socios | `pol_socios_personal` | ALL | gym_admin, gym_recepcion | USING (true) WITH CHECK (true) |
| socios | `pol_socios_cliente` | SELECT | gym_cliente | `id_socio = fn_id_socio_sesion()` |
| membresias | `pol_membresias_personal` | ALL | gym_admin, gym_recepcion | true |
| membresias | `pol_membresias_cliente` | SELECT | gym_cliente | `id_socio = fn_id_socio_sesion()` |
| pagos | `pol_pagos_personal` | SELECT | gym_admin, gym_recepcion | true |
| pagos | `pol_pagos_cliente` | SELECT | gym_cliente | `EXISTS (membresía de pagos.id_membresia con id_socio = fn_id_socio_sesion())` |
| reservas | `pol_reservas_personal` | ALL | gym_admin, gym_recepcion | true |
| reservas | `pol_reservas_cliente_ver` | SELECT | gym_cliente | `id_socio = fn_id_socio_sesion()` |
| reservas | `pol_reservas_cliente_crear` | INSERT | gym_cliente | WITH CHECK `id_socio = fn_id_socio_sesion()` |
| reservas | `pol_reservas_cliente_cancelar` | UPDATE | gym_cliente | USING `id_socio = fn_id_socio_sesion()` WITH CHECK `id_socio = fn_id_socio_sesion() AND estado = 'cancelada'` |

Si `app.id_socio` no está definido, `fn_id_socio_sesion()` devuelve NULL, la comparación nunca es verdadera y el cliente no ve nada (R23).

### 7.5 Usuarios de demostración (seed)

**Solo para desarrollo local.** Estas credenciales se publican en el repositorio y no deben usarse en ningún entorno real. El README debe indicarlo.

| Login | Contraseña (demo) | Rol | Socio |
|---|---|---|---|
| admin | admin123 | admin | — |
| recepcion | recepcion123 | recepcion | — |
| ana | ana12345 | cliente | Ana |
| bruno | bruno123 | cliente | Bruno |
| carla | carla123 | cliente | Carla |

El seed (`08_seed.sql`) crea estos usuarios con `sp_crear_usuario`, de modo que se almacenan solo los hashes. La contraseña de `gym_api` va en `.env` (con un `.env.example` versionado) y la aplica `01_gym_api_password.sh`.

### 7.6 Limitación conocida

`gym_admin` tiene `UPDATE (estado)` sobre `clases` y sobre `membresias`. Por eso un admin podría cancelar una clase o una membresía con un UPDATE directo. Las reglas de estado se cumplen igual (motivo obligatorio, `GY007`), pero así no se cancelan las reservas asociadas como exigen R08 y R18. La API usa siempre `sp_cancelar_clase` y `sp_cancelar_membresia`, que sí las liberan. Cerrar este hueco en la base requeriría que esos procedimientos fueran SECURITY DEFINER y retirar el UPDATE directo. Queda como mejora futura.

### 7.7 Archivos de implementación

| Archivo | Contenido |
|---|---|
| `00_roles.sql` | Roles `gym_owner`, `gym_admin`, `gym_recepcion`, `gym_cliente`, `gym_api` y sus membresías. |
| `01_gym_api_password.sh` | Asigna la contraseña de `gym_api` desde una variable de entorno. |
| `02_schema.sql` | Extensiones, tablas, restricciones e índices. |
| `03_functions.sql` | Funciones, incluidas `fn_autenticar` y las auxiliares de sesión. |
| `04_procedures.sql` | Procedimientos almacenados. |
| `05_views.sql` | Vistas. |
| `06_triggers.sql` | Funciones de trigger y triggers. |
| `07_security.sql` | GRANT/REVOKE, RLS y políticas. |
| `08_seed.sql` | Datos de ejemplo y usuarios demo. |
| `ejemplos.sql` | Consultas de negocio (sección 8) y pasos de la demostración. |

---

## 8. Consultas de negocio previstas

1. Ocupación promedio por actividad y franja horaria en las últimas 4 semanas.
2. Socios con membresía vigente sin asistencias en 30 días (riesgo de abandono).
3. Ingresos por mes y por plan desde `pagos`. Demuestra R01.
4. Recaudo por usuario de recepción y por método de pago (`pagos.id_usuario_registro`).
5. Tasa de no asistencia por socio, con una función de ventana para ordenarlos.
6. Instructores ordenados por porcentaje de ocupación.

---

## 9. Demostración

### Datos que el seed deja preparados

Se identifican por nombre, no por id:

- La clase "Spinning" de mañana a las 07:00 en "Sede Norte", con `cupo_maximo = 3` y 2 reservas confirmadas.
- Otra clase futura con cupo libre.
- Ana, con membresía Mensual vigente y sin reserva en el Spinning.
- Bruno, con membresía Mensual vigente que vence en unos días.
- Carla, con membresía vencida.
- Membresías antiguas del plan Mensual. El seed las inserta **antes** de subir `planes.precio`, porque el trigger toma el precio vigente al insertar.
- Los usuarios de la tabla 7.5.

### Cómo ejecutar los pasos en `psql`

Los pasos están en `ejemplos.sql`. Conectar como `gym_api` y envolver cada paso en una transacción que asuma un rol, igual que hace la API:

```
BEGIN; SET LOCAL ROLE gym_cliente;
SELECT set_config('app.id_socio', '<id Ana>', true), set_config('app.id_usuario', '<id usuario ana>', true);
... ;
COMMIT;
```

En la API, cada paso equivale a iniciar sesión con el usuario indicado y llamar al endpoint.

### Pasos

**Paso 1. Inicio de sesión.**
- `SELECT * FROM fn_autenticar('ANA', 'ana12345');` devuelve una fila con rol `cliente`. El login no distingue mayúsculas.
- Con la contraseña `'mala'` devuelve 0 filas, y la API responde 401.

**Paso 2. Ana (cliente) consulta la ocupación.**
`SELECT id_clase, actividad, cupo_maximo, reservas_activas, cupos_disponibles FROM vw_ocupacion_clases WHERE actividad = 'Spinning' AND sede = 'Sede Norte' AND inicio::date = CURRENT_DATE + 1;`
Muestra cupo 3, reservas 2, disponibles 1. Los conteos son globales aunque Ana no ve las reservas de otros.

**Paso 3. Ana reserva el último cupo.**
`CALL sp_reservar_clase(<id Ana>, <id clase>, NULL);` devuelve el id. En el paso 2, la clase queda con `cupos_disponibles = 0` y 100%.

**Paso 4. Errores de negocio.**
Cada uno en la sesión de su propio cliente:
- Ana repite la reserva: `23505` (409).
- Bruno reserva la misma clase: `GY001`, "La clase no tiene cupos disponibles" (409).
- Carla reserva la otra clase con cupo: `GY002`, "El socio no tiene membresía vigente para la fecha de la clase" (409).

**Paso 5. Recepción cobra a Carla.**
- Como `gym_recepcion`: `CALL sp_vender_membresia(<id Carla>, <id Mensual>, 'efectivo', NULL, NULL, NULL);`
- `SELECT socio, plan, estado_calculado, total_pagado, saldo_pendiente FROM vw_membresias_estado WHERE socio LIKE 'Carla%';` muestra el estado de cuenta, y el pago queda registrado a nombre de `recepcion`.
- Carla repite su reserva del paso 4 y ahora prospera.

**Paso 6. Aislamiento y permisos del cliente.**
Como Ana (`gym_cliente`):
- `SELECT count(DISTINCT id_socio) FROM vw_membresias_estado;` devuelve 1, y `SELECT * FROM pagos;` muestra solo sus pagos.
- `SELECT * FROM pagos p JOIN membresias m USING (id_membresia) WHERE m.id_socio = <id Bruno>;` devuelve 0 filas. Por la API, `GET /socios/<id Bruno>/estado-cuenta` responde 404 (R24).
- `CALL sp_reservar_clase(<id Bruno>, <id otra clase>, NULL);` falla con `GY008` (403).
- `UPDATE planes SET precio = 1 WHERE nombre = 'Mensual';` falla con `42501` (403).
- `SELECT * FROM usuarios;` falla con `42501` (403).
- `UPDATE reservas SET estado = 'asistio' WHERE id_reserva = <su reserva>;` falla con `42501` (403).
- `UPDATE reservas SET estado = 'cancelada' WHERE id_reserva = <reserva de Bruno>;` no da error, pero afecta 0 filas. Por la API, `PATCH /reservas/<id>` responde 404.

**Paso 7. Solo admin cambia precios; los valores históricos se conservan.**
- Como `gym_recepcion`: `UPDATE planes SET precio = precio * 1.15 WHERE nombre = 'Mensual';` falla con `42501`.
- Como `gym_admin`, la misma sentencia prospera.
- `SELECT socio, precio_acordado, precio_actual_plan FROM vw_membresias_estado WHERE plan = 'Mensual';` muestra que las membresías existentes, incluida la de Carla del paso 5, conservan el precio anterior.
- Recepción vende una renovación a Bruno, que queda con el precio nuevo y empieza el día siguiente al fin de su membresía actual.

**Paso opcional A. Concurrencia.**
Bruno y otro cliente, en dos sesiones `psql`, reservan el último cupo de una clase. La segunda espera el `COMMIT` de la primera y falla con `GY001`.

**Paso opcional B. Cancelación atómica.**
Como admin, `CALL sp_cancelar_clase(<id clase>, 'Instructor incapacitado', NULL);` devuelve 3. La misma llamada como recepción falla con `42501`.

---

## 10. Decisiones

### Aprobadas (D1 a D14)

| # | Decisión | Resolución |
|---|---|---|
| D1 | Pagos parciales | Pago completo al vender. `pagos` admite N para crecer después. |
| D2 | Descuentos | No. El precio siempre es el del plan. |
| D3 | Ventana de cancelación de reservas | Hasta el inicio de la clase. |
| D4 | Reservas al cancelar membresía | Se cancelan las no cubiertas por otra membresía, con `sp_cancelar_membresia` (incluido; es simple). |
| D5 | Acceso por sede | Todos los planes valen en todas las sedes. |
| D6 | Límite de reservas por semana | No en v1. |
| D7 | Reducir cupo con reservas | `trg_clases_validar_cupo` (incluido). |
| D8 | COMMIT en procedimientos | Sin COMMIT interno; la API controla la transacción. |
| D9 | Estados | `VARCHAR` + `CHECK`. |
| D10 | Zona horaria y moneda | `America/Bogota`, COP. |
| D11 | Historia en el seed | `DISABLE TRIGGER trg_reservas_validar` solo en esa sección. El seed corre como `gym_owner`. |
| D12 | Email único | Sin distinguir mayúsculas (`lower(email)`). Aplica también a `login`. |
| D13 | Datos personales | Solo baja lógica en v1. |
| D14 | Tabla `salas` | No se incluye. |

### Nuevas, derivadas de la seguridad (pendientes de confirmación)

| # | Decisión | Opciones | Recomendación |
|---|---|---|---|
| D15 | Respuesta cuando un cliente consulta datos de otro socio | (a) RLS devuelve 0 filas y la API responde 404. (b) Error 403. | **(a)**. RLS filtra en silencio, así que un 403 exigiría lógica extra en la API, y el 404 no revela si el recurso existe. Los 403 se reservan para acciones (`GY008`, `42501`). |
| D16 | Quién marca asistencia (no hay rol instructor) | (a) Admin y recepción. (b) Crear rol instructor. | **(a)**. El requisito define tres roles. Un rol instructor es una extensión futura. |
| D17 | Quién cancela membresías | (a) Solo admin. (b) También recepción. | **(a)**. Mínimo privilegio. Recepción cobra pero no anula ventas. |
| D18 | Quién crea usuarios cliente | (a) Solo admin. (b) Recepción, solo con rol cliente. (c) Además, autorregistro público. | **(a) + (c)**. El admin crea usuarios de personal y de socios existentes con `sp_crear_usuario`. Desde la versión con interfaz web, cualquiera crea **su propia** cuenta de cliente con `sp_registrar_cliente` (R28), que fija el rol en `cliente` y crea el socio a la vez. |
| D19 | Registrar quién cobró (`pagos.id_usuario_registro`) | (a) Incluir, nulo solo en el histórico. (b) No. | **(a)**. Da trazabilidad de caja a la recepción y una consulta de negocio más. Ya está en el modelo. |
| D20 | Cambio de contraseña, bloqueo por intentos fallidos, edición de datos propios por el cliente | (a) Fuera de v1. (b) Incluir. | **(a)**. Se documentan como trabajo futuro. |
| D21 | Dueño de los objetos | (a) Rol `gym_owner` NOLOGIN. (b) `postgres`. | **(a)**. Las funciones DEFINER no deben correr como superusuario. |
