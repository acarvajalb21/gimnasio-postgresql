# PULSAR Fitness Lab: membresías y clases con cupo limitado en PostgreSQL

Proyecto de portafolio sobre **PostgreSQL 16**. Modela **PULSAR Fitness Lab**, una cadena ficticia de gimnasios con varias sedes que vende membresías y ofrece clases grupales con cupo limitado. Una API en **FastAPI** expone las operaciones y una **interfaz web** permite usarlas por rol. Todo arranca con **Docker Compose**.

## Interfaz web

Al levantar el proyecto, abre <http://localhost:8000>. Entra con los botones de acceso rápido (usuarios demo) y cada rol ve su propio espacio:

| Rol | Qué ve |
|---|---|
| **Cliente** | Su membresía con días restantes, clases del día con ocupación en vivo, reservar y cancelar, historial y pagos. |
| **Recepción** | Clases de hoy, membresías por vencer, ficha de cada socio con estado de cuenta, **cobro de membresías**, registro de socios y asistencia. |
| **Admin** | Panel con ingresos por mes y ocupación por actividad, todo lo de recepción, cancelar clases, **cambiar precios** (con la prueba del precio congelado) y usuarios. |

**Crear cuenta.** En la pestaña *Crear cuenta* del inicio cualquiera se registra como cliente: `POST /auth/registro` ejecuta `CALL sp_registrar_cliente()`, que crea el socio y su usuario en una sola transacción (si el login ya existe, no queda un socio a medias) y cifra la contraseña con bcrypt dentro de PostgreSQL. La cuenta nueva entra directo y no tiene membresía: para reservar, recepción le cobra un plan.

**Todo se actualiza en vivo.** Cada cambio que se confirma en la base (reservas, clases, membresías, pagos, planes, socios, usuarios) dispara un trigger `trg_<tabla>_notificar` que hace `pg_notify('gym_cambios', ...)`. La API mantiene una conexión con `LISTEN gym_cambios` y reenvía cada aviso a los navegadores conectados por **Server-Sent Events** (`GET /eventos`). Cada pantalla vuelve a consultar lo que muestra con su propio rol y RLS, así que el aviso no lleva datos personales (solo `{tabla, op, id_clase}`). Abre dos ventanas, por ejemplo Ana en una y recepción en otra: cuando una reserva, el anillo de ocupación de la otra cambia solo. Un `ROLLBACK` no avisa.

Abajo hay una **Consola PostgreSQL** que muestra, por cada operación, qué objeto de la base la atendió (`CALL sp_reservar_clase()`, `vw_ocupacion_clases`, RLS…), con qué rol (`SET ROLE gym_cliente`) y el código de error cuando la base la rechaza (`GY001`, `42501`…). Los avisos que llegan por `NOTIFY` aparecen en violeta.

La interfaz son tres archivos estáticos en `app/web/` (HTML, CSS y JavaScript sin dependencias) que sirve la misma API.

## Qué problema resuelve

Una cadena de gimnasios tiene tres problemas recurrentes:

1. **Sobreventa de clases.** Dos personas reservan el último cupo al mismo tiempo y ambas quedan dentro.
2. **Reservas sin derecho.** Un socio reserva una clase en una fecha en que su membresía ya no está vigente.
3. **Precios históricos perdidos.** Al subir el precio de un plan se pierde lo que pagó cada socio y los reportes de ingresos quedan mal.

Además, cada tipo de usuario debe ver y hacer solo lo suyo: un cliente no ve los pagos de otro socio ni cambia precios.

La idea central es que **la base de datos garantiza estas reglas por sí misma**, aunque la aplicación se equivoque o alguien la salte. Para eso usa triggers con bloqueo de fila, restricciones de exclusión, procedimientos almacenados, roles de PostgreSQL y Row Level Security (RLS).

El modelo completo, con el **diagrama entidad-relación** (Mermaid, GitHub lo dibuja), las reglas R01 a R29, el catálogo de errores y la matriz de permisos, está en [docs/modelo.md](docs/modelo.md). El diagrama está en [la sección 2](docs/modelo.md#2-diagrama-entidad-relación).

## Arquitectura

```
Navegador (interfaz web en /), curl o /docs
        │  token Bearer          ▲ GET /eventos (Server-Sent Events)
        ▼                        │
  app  (FastAPI, puerto 8000)        Se conecta SIEMPRE como gym_api y, en cada
        │  host "db", puerto 5432    petición: BEGIN; SET LOCAL ROLE gym_<rol>; ... COMMIT;
        ▼                        ▲   Una conexión aparte hace LISTEN gym_cambios.
  db   (PostgreSQL 16)               Reglas, permisos y RLS viven aquí; los triggers
                                     trg_<tabla>_notificar hacen pg_notify al confirmar.
```

- El cliente solo habla con la API. **El puerto 5432 no se publica**; para inspeccionar la base se usa `docker compose exec db psql ...` (más abajo se explica cómo publicarlo si lo necesitas).
- La API usa un único usuario de conexión, `gym_api`, que no tiene privilegios propios. En cada petición asume el rol del usuario autenticado (`gym_admin`, `gym_recepcion` o `gym_cliente`) solo durante esa transacción.

## Estructura del repositorio

```
.
├── compose.yaml          Servicios db, app y (perfil test) db_test, app_test, tests
├── .env.example          Configuración de desarrollo; se copia a .env
├── docs/modelo.md        Modelo, diagrama ER, reglas, permisos y guion de demostración
├── sql/                  Scripts de inicialización, en orden alfabético
│   ├── 00_roles.sql              extensiones, roles y privilegios de base
│   ├── 01_gym_api_password.sh    fija la contraseña de gym_api desde GYM_API_PASSWORD
│   ├── 02_schema.sql             tablas, restricciones e índices
│   ├── 03_functions.sql          funciones
│   ├── 04_procedures.sql         procedimientos almacenados
│   ├── 05_views.sql              vistas
│   ├── 06_triggers.sql           triggers
│   ├── 07_security.sql           GRANT y políticas RLS
│   ├── 08_seed.sql               datos ficticios de demostración
│   └── ejemplos.sql              consultas de negocio (se ejecuta a mano)
├── app/                  API FastAPI (paquete gym_api, Dockerfile, requirements.txt)
│   ├── gym_api/eventos.py        LISTEN gym_cambios → GET /eventos (Server-Sent Events)
│   └── web/                      interfaz web PULSAR (index.html, styles.css, app.js)
└── tests/                Pruebas pytest de BD y de API (ver tests/README.md)
```

## Requisitos

- **Docker** con **Docker Compose v2** (Docker Desktop en Windows o macOS; Docker Engine en Linux).
- `curl` para la demostración en bash o Git Bash. En Windows también sirve PowerShell, que trae `Invoke-RestMethod`.
- No necesitas Python ni PostgreSQL instalados.

## Arranque

```bash
git clone <url-del-repositorio> gimnasio
cd gimnasio
cp .env.example .env              # PowerShell: Copy-Item .env.example .env
docker compose up -d --build --wait  # --wait: espera a que db y app estén "healthy"
docker compose ps                     # db y app: "Up ... (healthy)"
```

La primera vez, PostgreSQL crea la base `gimnasio` y ejecuta los scripts de `sql/` en orden. La API arranca solo cuando la base está lista: Compose espera a que el healthcheck de `db` (`pg_isready`) responda, y eso ocurre después de que terminan todos los scripts.

Comprueba que todo responde:

```bash
curl http://localhost:8000/health    # {"estado":"ok","base_de_datos":"ok"}
```

La interfaz web está en <http://localhost:8000> y la documentación interactiva de la API en <http://localhost:8000/docs>. El botón **Authorize** acepta cualquiera de los usuarios demo. Hay más ejemplos de peticiones, con sus respuestas esperadas, en [app/ejemplos_http.md](app/ejemplos_http.md).

### Qué ocurre al volver a arrancar

| Comando | Contenedores | Datos (volumen `pgdata`) | Scripts de `sql/` |
|---|---|---|---|
| `docker compose stop` / `start` | se detienen y reanudan | se conservan | no se ejecutan |
| `docker compose down` y luego `up -d` | se recrean | **se conservan** | **no se ejecutan** |
| `docker compose down -v` y luego `up -d` | se recrean | **se borran** | se ejecutan de nuevo sobre una base vacía |

La imagen oficial de PostgreSQL solo ejecuta `/docker-entrypoint-initdb.d` cuando el directorio de datos está vacío. En el log aparece `Skipping initialization`. Consecuencias:

- Si cambias un script de `sql/`, el cambio no se aplica a una base existente. Recrea la base con `docker compose down -v`.
- `GYM_API_PASSWORD` solo se aplica al crear la base. Si la cambias en `.env` después, la API no podrá conectarse. Vuelve al valor anterior o ejecuta `docker compose exec db psql -U postgres -c "ALTER ROLE gym_api PASSWORD 'nuevo_valor'"`.
- El seed usa fechas **relativas al día en que se cargó** ("mañana", "vence en 3 días"). Si el volumen tiene varios días, la demostración ya no cuadra. Recrea la base con `docker compose down -v`.

> `docker compose down -v` borra todos los datos de la base de demostración. No afecta a nada fuera de este proyecto.

### Consultas de negocio

`sql/ejemplos.sql` contiene seis consultas de negocio de solo lectura (ocupación por franja, riesgo de abandono, ingresos por mes y plan, etc.). No forma parte de la carga inicial. Ejecútalo así:

```bash
docker compose exec db psql -U postgres -d gimnasio -f /docker-entrypoint-initdb.d/ejemplos.sql
```

En Git Bash antepón `MSYS_NO_PATHCONV=1` (ver [Solución de problemas](#solución-de-problemas)).

### Publicar el puerto de PostgreSQL (opcional)

Si quieres conectar un cliente gráfico (DBeaver, pgAdmin), crea un archivo `compose.override.yaml` junto a `compose.yaml`. Compose lo combina automáticamente y está excluido de git.

```yaml
services:
  db:
    ports:
      - "127.0.0.1:5433:5432"
```

Después de `docker compose up -d`, conéctate a `localhost:5433`, base `gimnasio`, usuario `postgres` y la contraseña `POSTGRES_PASSWORD` de tu `.env`.

## Pruebas

```bash
docker compose --profile test run --rm tests
```

El perfil `test` levanta una pila **aparte y desechable**:

- `db_test`: un PostgreSQL en memoria (tmpfs), inicializado con los mismos scripts.
- `app_test`: la misma API, conectada a `db_test`.
- `tests`: pytest. Crea su propia base `gimnasio_test_<hex>` en `db_test`, ejecuta allí `sql/[0-9]*.sql` y la borra al terminar.

Las pruebas **nunca tocan** el servicio `db` ni el volumen `pgdata`, así que tus datos de demostración quedan intactos. Los argumentos extra se pasan a pytest, por ejemplo `docker compose --profile test run --rm tests -m "not api" -x`. Las marcas y la cobertura están en [tests/README.md](tests/README.md).

La primera ejecución construye las imágenes y tarda unos minutos; la suite completa (353 pruebas) tarda entre 3 y 8 minutos según el equipo. Si cambiaste el código de `app/` o `tests/requirements.txt`, reconstruye antes con `docker compose --profile test build`.

Al terminar, apaga la pila de pruebas:

```bash
docker compose --profile test rm -sf db_test app_test
```

## Roles y usuarios de demostración

> **Solo para desarrollo local.** Estas credenciales están publicadas en el repositorio. No las uses en ningún entorno real.

| Login | Contraseña | Rol | Socio |
|---|---|---|---|
| `admin` | `admin123` | admin | — |
| `recepcion` | `recepcion123` | recepcion | — |
| `ana` | `ana12345` | cliente | Ana Gómez (id_socio 1) |
| `bruno` | `bruno123` | cliente | Bruno Díaz (id_socio 2) |
| `carla` | `carla123` | cliente | Carla Ruiz (id_socio 3) |

Matriz resumida (completa en [docs/modelo.md, sección 7.2](docs/modelo.md#72-matriz-rol--operación)):

| Operación | admin | recepcion | cliente |
|---|:-:|:-:|:-:|
| Ver sedes, planes, clases y ocupación | sí | sí | sí |
| Crear o editar planes y **cambiar precios** | sí | no | no |
| Programar clases, ajustar cupo, cancelar clases | sí | no | no |
| Registrar y editar socios | sí | sí | no |
| **Cobrar** (vender membresía con su pago) | sí | sí | no |
| Cancelar membresías | sí | no | no |
| Ver estado de cuenta | todos | todos | solo el suyo |
| Reservar | para cualquiera | para cualquiera | solo para sí |
| Cancelar reservas | cualquiera | cualquiera | solo las suyas |
| Marcar asistencia | sí | sí | no |
| Crear usuarios | sí | no | no |
| Crear su propia cuenta de cliente (sin sesión) | — | — | sí, vía `sp_registrar_cliente` |

Los permisos no dependen de la API. Los imponen `GRANT` por rol y políticas RLS. Por eso un cliente que consulta el estado de cuenta de otro socio recibe 404: la fila no existe para él.

## Objetos programables

| Tipo | Nombre | Para qué |
|---|---|---|
| Función | `fn_membresia_vigente` | Devuelve la membresía vigente de un socio en una fecha. Única definición de "vigente". |
| Función | `fn_cupos_disponibles` | Cupos libres de una clase, contando todas las reservas aunque consulte un cliente. |
| Función | `fn_autenticar` | Valida login y contraseña (bcrypt) dentro de la base. La API nunca lee el hash. |
| Procedimiento | `sp_vender_membresia` | Cobrar: crea la membresía y su pago en una sola transacción. |
| Procedimiento | `sp_reservar_clase` | Punto de entrada para reservar. Un cliente solo puede reservar para sí. |
| Procedimiento | `sp_cancelar_clase` | Cancela una clase y libera todas sus reservas de una vez. |
| Procedimiento | `sp_cancelar_membresia` | Cancela una membresía y las reservas futuras que dependían de ella. |
| Procedimiento | `sp_crear_usuario` | Crea usuarios con el hash bcrypt generado en la base. |
| Procedimiento | `sp_registrar_cliente` | Registro público: crea socio y usuario cliente en una sola transacción. Solo lo ejecuta `gym_api`. |
| Vista | `vw_ocupacion_clases` | Ocupación por clase: actividad, sede, instructor, cupo, reservas y porcentaje. |
| Vista | `vw_membresias_estado` | Estado de cuenta: precio acordado frente al actual, vigencia, total pagado y saldo. Respeta RLS. |
| Trigger | `trg_reservas_validar` | Guardián del cupo. Bloquea la clase (`FOR UPDATE`) y valida cupo, vigencia y cruces de horario. |
| Trigger | `trg_membresias_condiciones` | Congela precio y fechas al vender; impide modificarlos después. |
| Trigger | `trg_clases_validar_cupo` | Impide bajar el cupo por debajo de las reservas existentes. |
| Trigger | `trg_clases_validar_recursos` | Impide programar clases en una sede inactiva o con un instructor inactivo. |
| Trigger | `trg_<tabla>_notificar` (7) | `pg_notify('gym_cambios')` al confirmar cada cambio; alimenta las pantallas en vivo. |

También usa `pgcrypto`, `btree_gist` y restricciones `EXCLUDE` para impedir membresías solapadas del mismo socio y clases solapadas del mismo instructor.

## Demostración

Recorrido de cinco minutos sobre los datos del seed. Cada paso hace una operación por la API y comprueba el efecto en PostgreSQL con una consulta a una vista.

Datos que usa (todos en `sql/08_seed.sql`):

- La clase **Spinning de mañana a las 07:00 en Sede Norte**, con cupo 3 y 2 reservas confirmadas.
- **Ana** (id_socio 1), con membresía Mensual vigente. **Bruno** (2), vigente. **Carla** (3), con la membresía vencida.
- El plan **Mensual** (id_plan 1). Cuesta 135.000; las membresías antiguas se vendieron a 120.000.

Ejecuta los pasos en orden, una sola vez, sobre una base recién creada. Para repetir la demostración desde cero: `docker compose down -v && docker compose up -d --wait`.

### bash o Git Bash (curl)

```bash
API=http://localhost:8000

# Funciones de apoyo: login devuelve el token; sql ejecuta una consulta como superusuario.
login() { curl -s -X POST "$API/auth/login" -H 'Content-Type: application/json' \
            -d "{\"login\":\"$1\",\"password\":\"$2\"}" | sed -E 's/.*"access_token":"([^"]+)".*/\1/'; }
sql()   { docker compose exec -T db psql -U postgres -d gimnasio -c "$1"; }

# 1. Ana inicia sesión. Con una contraseña errónea la API responde 401.
ANA=$(login ana ana12345)
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$API/auth/login" \
     -H 'Content-Type: application/json' -d '{"login":"ana","password":"mala"}'      # 401

# 2. Ocupación del Spinning de mañana: cupo 3, 2 reservas, 1 disponible.
CLASE=$(docker compose exec -T db psql -U postgres -d gimnasio -tAc \
  "SELECT id_clase FROM vw_ocupacion_clases WHERE actividad = 'Spinning' AND sede = 'Sede Norte' AND inicio::date = CURRENT_DATE + 1")
echo "Clase: $CLASE"
curl -s "$API/clases/$CLASE" -H "Authorization: Bearer $ANA"; echo     # Ana la consulta por la API

# 3. Ana reserva el último cupo por la API (201) ...
curl -s -X POST "$API/reservas" -H "Authorization: Bearer $ANA" \
     -H 'Content-Type: application/json' -d "{\"id_socio\":1,\"id_clase\":$CLASE}"; echo
# ... y PostgreSQL lo refleja: 3 reservas, 0 disponibles, 100.0 %.
sql "SELECT id_clase, cupo_maximo, reservas_activas, cupos_disponibles, porcentaje_ocupacion
       FROM vw_ocupacion_clases WHERE id_clase = $CLASE"

# 4. Errores de negocio, ambos 409:
#    Ana repite la reserva (duplicado) y Bruno intenta reservar la clase llena (GY001).
curl -s -w '  -> %{http_code}\n' -X POST "$API/reservas" -H "Authorization: Bearer $ANA" \
     -H 'Content-Type: application/json' -d "{\"id_socio\":1,\"id_clase\":$CLASE}"
BRUNO=$(login bruno bruno123)
curl -s -w '  -> %{http_code}\n' -X POST "$API/reservas" -H "Authorization: Bearer $BRUNO" \
     -H 'Content-Type: application/json' -d "{\"id_socio\":2,\"id_clase\":$CLASE}"

# 5. Recepción cobra a Carla un plan Mensual (201). El pago queda a nombre de "recepcion".
RECEPCION=$(login recepcion recepcion123)
curl -s -X POST "$API/membresias" -H "Authorization: Bearer $RECEPCION" \
     -H 'Content-Type: application/json' -d '{"id_socio":3,"id_plan":1,"metodo_pago":"efectivo"}'; echo
sql "SELECT socio, plan, precio_acordado, estado_calculado, total_pagado, saldo_pendiente
       FROM vw_membresias_estado WHERE id_socio = 3 ORDER BY fecha_inicio DESC LIMIT 1"

# 6. Recepción no puede cambiar precios (403); admin sí (200).
curl -s -w '  -> %{http_code}\n' -X PATCH "$API/planes/1" -H "Authorization: Bearer $RECEPCION" \
     -H 'Content-Type: application/json' -d '{"precio":155250}'
ADMIN=$(login admin admin123)
curl -s -w '  -> %{http_code}\n' -X PATCH "$API/planes/1" -H "Authorization: Bearer $ADMIN" \
     -H 'Content-Type: application/json' -d '{"precio":155250}'

# 7. Las membresías ya vendidas conservan su precio; solo cambia el precio actual del plan.
sql "SELECT socio, fecha_inicio, precio_acordado, precio_actual_plan, estado_calculado
       FROM vw_membresias_estado WHERE plan = 'Mensual' AND id_socio IN (1, 2, 3) ORDER BY id_socio, fecha_inicio"
```

### PowerShell (Invoke-RestMethod)

```powershell
$API = "http://localhost:8000"

function Get-Token($login, $password) {
    $body = @{ login = $login; password = $password } | ConvertTo-Json
    (Invoke-RestMethod -Method Post -Uri "$API/auth/login" -ContentType "application/json" -Body $body).access_token
}
function Invoke-Api($method, $path, $token, $body) {
    $params = @{ Method = $method; Uri = "$API$path"; Headers = @{ Authorization = "Bearer $token" } }
    if ($body) { $params.ContentType = "application/json"; $params.Body = ($body | ConvertTo-Json) }
    try   { Invoke-RestMethod @params | ConvertTo-Json -Depth 5 }
    catch { "HTTP $([int]$_.Exception.Response.StatusCode): $($_.ErrorDetails.Message)" }
}
function Invoke-Sql($consulta) { docker compose exec -T db psql -U postgres -d gimnasio -c $consulta }

# 1. Ana inicia sesión. Con una contraseña errónea la API responde 401.
$ANA = Get-Token "ana" "ana12345"
try { Get-Token "ana" "mala" } catch { "HTTP $([int]$_.Exception.Response.StatusCode)" }      # HTTP 401

# 2. Ocupación del Spinning de mañana: cupo 3, 2 reservas, 1 disponible.
$CLASE = docker compose exec -T db psql -U postgres -d gimnasio -tAc "SELECT id_clase FROM vw_ocupacion_clases WHERE actividad = 'Spinning' AND sede = 'Sede Norte' AND inicio::date = CURRENT_DATE + 1"
"Clase: $CLASE"
Invoke-Api Get "/clases/$CLASE" $ANA

# 3. Ana reserva el último cupo y PostgreSQL lo refleja: 0 disponibles, 100.0 %.
Invoke-Api Post "/reservas" $ANA @{ id_socio = 1; id_clase = [int]$CLASE }
Invoke-Sql "SELECT id_clase, cupo_maximo, reservas_activas, cupos_disponibles, porcentaje_ocupacion FROM vw_ocupacion_clases WHERE id_clase = $CLASE"

# 4. Errores de negocio, ambos 409: duplicado de Ana y clase llena para Bruno (GY001).
Invoke-Api Post "/reservas" $ANA @{ id_socio = 1; id_clase = [int]$CLASE }
$BRUNO = Get-Token "bruno" "bruno123"
Invoke-Api Post "/reservas" $BRUNO @{ id_socio = 2; id_clase = [int]$CLASE }

# 5. Recepción cobra a Carla un plan Mensual.
$RECEPCION = Get-Token "recepcion" "recepcion123"
Invoke-Api Post "/membresias" $RECEPCION @{ id_socio = 3; id_plan = 1; metodo_pago = "efectivo" }
Invoke-Sql "SELECT socio, plan, precio_acordado, estado_calculado, total_pagado, saldo_pendiente FROM vw_membresias_estado WHERE id_socio = 3 ORDER BY fecha_inicio DESC LIMIT 1"

# 6. Recepción no puede cambiar precios (403); admin sí.
Invoke-Api Patch "/planes/1" $RECEPCION @{ precio = 155250 }
$ADMIN = Get-Token "admin" "admin123"
Invoke-Api Patch "/planes/1" $ADMIN @{ precio = 155250 }

# 7. Las membresías ya vendidas conservan su precio.
Invoke-Sql "SELECT socio, fecha_inicio, precio_acordado, precio_actual_plan, estado_calculado FROM vw_membresias_estado WHERE plan = 'Mensual' AND id_socio IN (1, 2, 3) ORDER BY id_socio, fecha_inicio"
```

### Qué deberías ver

| Paso | Resultado |
|---|---|
| 1 | Login correcto devuelve un token; contraseña errónea, **401**. |
| 2 | `cupo_maximo 3`, `reservas_activas 2`, `cupos_disponibles 1`, `porcentaje_ocupacion 66.7`. |
| 3 | **201** con el `id_reserva`. En la vista: `reservas_activas 3`, `cupos_disponibles 0`, `100.0`. |
| 4 | Duplicado de Ana: **409**. Bruno: **409** `GY001`, "La clase no tiene cupos disponibles". |
| 5 | **201** con la membresía nueva de Carla. En la vista: `Carla Ruiz`, `Mensual`, `135000.00`, `vigente`, pagado completo y saldo 0. |
| 6 | Recepción: **403**. Admin: **200**, el plan Mensual pasa a 155.250. |
| 7 | Las membresías de Ana, Bruno y Carla conservan `precio_acordado` 120.000 o 135.000, incluida la que se acaba de vender a Carla, mientras `precio_actual_plan` muestra 155.250. |

El guion completo, con más casos (aislamiento entre clientes, concurrencia, cancelación atómica), está en [docs/modelo.md, sección 9](docs/modelo.md#9-demostración).

## Solución de problemas

**El puerto 8000 está ocupado.** Cambia `APP_PORT` en `.env` (por ejemplo, `APP_PORT=8080`), ejecuta `docker compose up -d` y usa ese puerto en las URL (`API=http://localhost:8080`).

**La demostración no cuadra (no hay Spinning "mañana", Bruno ya venció, etc.).** El seed se cargó otro día y sus fechas son relativas a ese día. Recrea la base:

```bash
docker compose down -v
docker compose up -d --wait
```

**`db` no llega a "healthy" y el log muestra `set: -\r: invalid option`, `$'\r': command not found` o un error en `01_gym_api_password.sh`.** El script se guardó con finales de línea CRLF de Windows. El repositorio incluye `.gitattributes` para que git lo descargue con LF. Si lo clonaste antes o lo editaste con un editor que cambió los finales:

```bash
rm -r sql && git checkout -- sql                 # PowerShell: Remove-Item -Recurse sql; git checkout -- sql
docker compose down -v && docker compose up -d --wait   # la inicialización falló: recrear la base
```

`git checkout` vuelve a extraer `sql/` aplicando `.gitattributes`, es decir, con LF.

**La API responde 503 o el log de `app` dice `password authentication failed for user "gym_api"`.** Cambiaste `GYM_API_PASSWORD` después de crear la base. Ver [Qué ocurre al volver a arrancar](#qué-ocurre-al-volver-a-arrancar).

**En Git Bash, `psql -f /docker-entrypoint-initdb.d/...` responde `C:/Program Files/Git/docker-entrypoint-initdb.d/...: No such file or directory`.** Git Bash convierte las rutas que empiezan por `/`. Antepón `MSYS_NO_PATHCONV=1` al comando. En PowerShell y en Linux o macOS no hace falta.

**En la salida de `psql` desde Windows PowerShell 5.1 las tildes salen raras.** Es la página de códigos de la consola, no los datos. Ejecuta antes `[Console]::OutputEncoding = [Text.Encoding]::UTF8`. Las respuestas de la API declaran `charset=utf-8` y se muestran bien.

**Ver los logs:** `docker compose logs -f db app`.

## Datos de ejemplo

Todos los datos del seed son ficticios: nombres, documentos, correos (`*.example`) y teléfonos.
