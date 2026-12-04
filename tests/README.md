# Pruebas de QA (tests/)

Pruebas independientes que verifican que la base de datos y la API cumplen las reglas
R01–R29, los errores GY001–GY008 y la matriz de permisos de `docs/modelo.md`.
Los resultados esperados se derivaron del modelo, no de la implementación.
Cada fallo indica la regla incumplida, por ejemplo `[R10/GY001] ...`.

## Convenciones de entorno (respetarlas en Docker Compose)

| Variable | Obligatoria | Uso |
|---|---|---|
| `TEST_DB_ADMIN_DSN` | Sí, para pruebas de BD | DSN de un **superusuario** del servidor de pruebas. Ejemplo: `host=db port=5432 user=postgres password=... dbname=postgres` |
| `GYM_API_PASSWORD` | No | Contraseña de `gym_api`. La fixture ejecuta `ALTER ROLE gym_api LOGIN PASSWORD ...` con este valor, como el `.sh` de `sql/`. Sin esta variable se omiten las pruebas marcadas `gym_api`. Las de concurrencia usan entonces el superusuario con `SET ROLE`. |
| `API_URL` | No | URL base de la API (`http://app:8000`). Sin ella se omiten las pruebas `api`. |
| `API_DB_DSN` | No | DSN de superusuario de la base **que usa la API**. Se usa para preparar datos propios del recorrido HTTP, comprobar el efecto en PostgreSQL y borrarlos al final. |
| `GYM_SQL_DIR` | No | Carpeta de scripts. Por defecto, `<repo>/sql`. |
| `GYM_SQL_EXCLUDE` | No | Scripts a omitir, separados por comas; por ejemplo, `08_seed.sql`. Las pruebas `seed` se omiten si faltan los usuarios demo. |
| `KEEP_TEST_DB=1` | No | Conserva la base de pruebas para depurar. |

### Base exclusiva

Cada sesión de pytest:

1. Crea `gimnasio_test_<hex>` en el servidor de `TEST_DB_ADMIN_DSN`.
2. Ejecuta `sql/[0-9]*.sql` en orden alfabético. Usa `psql -v ON_ERROR_STOP=1` si existe y, si no, psycopg, que no admite metacomandos.
3. Fija la contraseña de `gym_api`.
4. Borra la base al final con `DROP DATABASE ... WITH (FORCE)`.

Requisitos para `sql/`:

- Los scripts deben poder ejecutarse en una base nueva aunque los roles ya existan en el clúster.
- No deben hacer `\connect` ni depender del nombre `gimnasio`. Para `GRANT CONNECT`, usen `current_database()`.

### Aislamiento entre pruebas

- La mayoría de las pruebas corre en **una transacción que se revierte**: fixtures `db` y `datos`. Los roles se asumen con `SET LOCAL ROLE`, igual que la API.
- Las pruebas de concurrencia y de `gym_api` comprometen datos (`db_commit`) con nombres únicos en la base exclusiva. Esa base se descarta al terminar.
- Los datos propios son pequeños y sus totales se calculan a mano en cada docstring. El constructor está en `helpers.Datos`.
- **Dependen del seed** solo `test_demo_seed.py` y las pruebas de `test_api.py` con la marca `seed`, que usan los usuarios demo. Si el seed falta, se omiten.

## Cómo ejecutar

Contra un PostgreSQL efímero propio, sin depender de Windows ni de Compose:

```bash
bash tests/ejecutar_efimero.sh                 # todo lo de BD (las pruebas api se omiten sin API_URL)
bash tests/ejecutar_efimero.sh -m "not seed"   # solo datos propios
```

Con Docker Compose, cuando exista el servicio `tests`:

```bash
docker compose --profile test run --rm tests
```

El servicio debe usar `python:3.12-slim` con `postgresql-client`, montar el repositorio, usar `tests/` como directorio de trabajo, ejecutar `pip install -r requirements.txt && python -m pytest` y definir las variables de la tabla anterior.

Ejecución directa con Python:

```bash
pip install -r tests/requirements.txt
TEST_DB_ADMIN_DSN="host=localhost port=5433 user=postgres password=postgres dbname=postgres" \
GYM_API_PASSWORD=... python -m pytest tests
```

Marcas: `api`, `seed`, `concurrencia` y `gym_api`. Por ejemplo, `-m "not api"`.

## Cobertura

| Archivo | Qué cubre |
|---|---|
| `test_catalogo.py` | Tablas de `gym_owner` (D21), extensiones, RLS habilitado y no forzado, nombres de triggers, DEFINER/INVOKER, `search_path`, ausencia de EXECUTE para PUBLIC, `security_invoker` de las vistas, roles y `gym_api` con INHERIT FALSE / SET TRUE (R23) |
| `test_integridad.py` | FK RESTRICT (R19, 23503), UNIQUE (nombres, documento, email y login sin distinguir mayúsculas, D12; referencia parcial), todos los CHECK con fronteras, EXCLUDE de membresías (R04) e instructores (R09), índice parcial de reservas (R14) e identidad GENERATED ALWAYS |
| `test_funciones.py` | `fn_membresia_vigente`: fronteras inclusivas, cancelada, NULL y fecha por defecto en Bogotá (R07, R20). `fn_cupos_disponibles`: estados que ocupan cupo, llena, cancelada, GY005 y conteo global para el cliente (R10). `fn_autenticar`: válido, mayúsculas y cinco tipos de fallo con 0 filas (R21). Funciones de sesión |
| `test_procedimientos.py` | `sp_vender_membresia`: pago, precio y fecha congelados, quién cobró, fecha automática, fronteras y 7 errores sin rastro (R01, R02, R04, R05, R06). `sp_reservar_clase`: GY001 a GY008, 23505, R12 con zona horaria y orden de validación. `sp_cancelar_clase` y `sp_cancelar_membresia`, con **fallo inyectado a mitad** que debe revertirlo todo (R08, R18). `sp_crear_usuario` con contraseñas de 8/72 y 7/73 caracteres y 10 errores (R22) |
| `test_triggers.py` | `trg_membresias_condiciones`: R01, R02 con el ejemplo del modelo, R03/GY007 por columna y reactivación. `trg_reservas_validar`: cupo por INSERT directo y tabla completa de transiciones R17/D3. `trg_clases_validar_cupo` (R11) |
| `test_vistas.py` | Conteos exactos de `vw_ocupacion_clases` en 5 clases (75.0, 0.0, 66.7, 14.3 y 100.0) y visión global del cliente. `vw_membresias_estado` con 7 socios: estados, total pagado y saldo con pagos múltiples, parciales o ausentes, precio acordado frente al actual, independencia de la zona horaria y RLS |
| `test_permisos.py` | Matriz de la sección 7.2/7.3: 33 operaciones por 3 roles, más RLS del cliente (R24), fail-closed (R23), R25 y `gym_api` sin `SET ROLE` |
| `test_concurrencia.py` | Último cupo con dos conexiones: la segunda espera y falla con GY001. Ráfaga de 8 solicitudes sobre 3 cupos. Cambio de cupo frente a reserva en ambos órdenes (R11). Dos ventas simultáneas al mismo socio (R04/R06) |
| `test_demo_seed.py` | Pasos 1 a 7 y paso opcional B de la sección 9, sobre el seed y revertidos |
| `test_registro_y_avisos.py` | `sp_registrar_cliente`: socio y usuario cliente con bcrypt, normalización, sin membresía, **atomicidad** ante login inválido o repetido, contraseña corta y email inválido (no queda socio huérfano), duplicados 23505, y `gym_api` solo por el procedimiento (R28). `LISTEN gym_cambios`: payload `{tabla, op, id_clase}` sin datos personales, ningún aviso tras `ROLLBACK`, los 7 triggers. API: `POST /auth/registro` (201, login posterior, 409, campos extra como `rol` → 422, RLS del registrado) y `GET /eventos` (401 sin token; un registro hecho por otro usuario llega por SSE) (R29) |
| `test_api.py` | Login, reserva, verificación en BD, duplicado 409, GY001 409, GY008 403, estado de cuenta ajeno 404, asistencia del cliente 403, cancelación y verificación en BD, y 401 |

## Interpretaciones de QA donde el modelo no es explícito

- `sp_vender_membresia` con `p_fecha_inicio` NULL y última membresía activa ya vencida: empieza **hoy**, no al día siguiente de un fin pasado.
- `dias_restantes` se calcula como `fecha_fin - hoy`. `por_vencer` significa `dias_restantes <= 7`.
- `fn_membresia_vigente` sin fecha usa la fecha de Bogotá (R20), aunque la firma diga `DEFAULT CURRENT_DATE`.
- En un UPDATE de una reserva ajena hecho por un cliente, el modelo espera 42501, pero PostgreSQL filtra con USING y devuelve UPDATE 0. Se aceptan ambos resultados siempre que la fila no cambie.
