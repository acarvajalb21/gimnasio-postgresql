# Ejemplos de solicitudes HTTP (API del gimnasio)

Suponen una base **recién cargada con el seed el mismo día** ("mañana" en el seed es relativo a la fecha de carga) y la API en `http://localhost:8000`. Los usuarios demo (admin/admin123, recepcion/recepcion123, ana/ana12345, bruno/bruno123, carla/carla123) son **solo para desarrollo local**.

Los ids se buscan por nombre con `jq`, sin suponerlos. Documentación interactiva: `http://localhost:8000/docs` (botón **Authorize**).

Formato de error en todas las respuestas: `{"error": "<SQLSTATE o código>", "detalle": "<mensaje>"}`. Los errores de validación añaden `campos`.

```bash
API=http://localhost:8000
tok() { curl -s -X POST $API/auth/login -H 'Content-Type: application/json' \
          -d "{\"login\":\"$1\",\"password\":\"$2\"}" | jq -r .access_token; }
ANA=$(tok ana ana12345); BRUNO=$(tok bruno bruno123); CARLA=$(tok carla carla123)
ADMIN=$(tok admin admin123); REC=$(tok recepcion recepcion123)
H() { echo "Authorization: Bearer $1"; }
```

## 0. Salud

```bash
curl -s $API/health
```
`200 {"estado":"ok","base_de_datos":"ok"}`. Si la base no responde, devuelve `503`.

## 1. Inicio de sesión (R21)

```bash
curl -s -X POST $API/auth/login -H 'Content-Type: application/json' -d '{"login":"ANA","password":"ana12345"}'
```
`200 {"access_token":"…","token_type":"bearer","rol":"cliente","id_socio":1,"expira_en_segundos":3600}`. El login no distingue mayúsculas.

```bash
curl -s -X POST $API/auth/login -d 'username=admin&password=admin123'     # formulario OAuth2: 200
curl -s -X POST $API/auth/login -H 'Content-Type: application/json' -d '{"login":"ana","password":"mala"}'
```
Con contraseña errónea, login inexistente o contraseña vacía: `401 {"error":"NO_AUTENTICADO","detalle":"Credenciales inválidas."}`.

Sin token, o con un token inválido o vencido: `401`.

## 2. Ana consulta la ocupación (vista `vw_ocupacion_clases`)

```bash
MANANA=$(TZ=America/Bogota date -d tomorrow +%F)
curl -s -G $API/clases -H "$(H $ANA)" --data-urlencode "sede=Sede Norte" \
     --data-urlencode actividad=Spinning --data-urlencode fecha=$MANANA
SPIN=$(curl -s -G $API/clases -H "$(H $ANA)" --data-urlencode "sede=Sede Norte" \
       --data-urlencode actividad=Spinning --data-urlencode fecha=$MANANA | jq '.[0].id_clase')
YOGA=$(curl -s -G $API/clases -H "$(H $ANA)" --data-urlencode "sede=Sede Norte" \
       --data-urlencode actividad=Yoga --data-urlencode fecha=$MANANA | jq '.[0].id_clase')
```
`200`: el Spinning muestra `cupo_maximo 3, reservas_activas 2, cupos_disponibles 1`. Los conteos son globales aunque Ana solo ve sus propias reservas.

Otros filtros: `desde`, `hasta`, `estado`, `futuras=true` y `con_cupo=true`. `GET /clases/ocupacion` es un alias.

## 3. Reservas (`sp_reservar_clase`)

```bash
ID_ANA=$(curl -s $API/socios -H "$(H $ANA)" | jq '.[0].id_socio')     # el cliente solo se ve a sí mismo
curl -s -X POST $API/reservas -H "$(H $ANA)" -H 'Content-Type: application/json' \
     -d "{\"id_socio\":$ID_ANA,\"id_clase\":$SPIN}"
```
`201 {"id_reserva":…, "estado":"confirmada", "actividad":"Spinning", …}`. Después, `GET /clases/$SPIN` muestra `cupos_disponibles 0` y `porcentaje_ocupacion 100.0`. Un cliente puede omitir `id_socio`, y se usa el suyo.

| Solicitud | Resultado esperado |
|---|---|
| Ana repite la misma reserva | `409 {"error":"23505","detalle":"El socio ya tiene una reserva activa en esta clase"}` |
| Bruno reserva el Spinning: `POST /reservas {"id_clase":$SPIN}` con `$BRUNO` | `409 {"error":"GY001","detalle":"La clase no tiene cupos disponibles"}` |
| Carla reserva el Yoga (membresía vencida) | `409 {"error":"GY002","detalle":"El socio no tiene membresía vigente para la fecha de la clase (…)"}` |
| Ana reserva para Bruno: `{"id_socio":<id Bruno>,"id_clase":$YOGA}` | `403 {"error":"GY008","detalle":"Un cliente solo puede reservar para sí mismo"}` |
| `POST /reservas` sin `id_clase` | `422 {"error":"VALIDACION",…,"campos":[{"campo":"id_clase",…}]}` |

```bash
RID=<id_reserva de Ana>
curl -s -X PATCH $API/reservas/$RID -H "$(H $ANA)" -H 'Content-Type: application/json' -d '{"estado":"asistio"}'
```
`403 {"error":"42501","detalle":"Permiso denegado: un cliente solo puede cancelar sus reservas"}`.

Si Bruno aplica el mismo PATCH sobre la reserva de Ana, obtiene `404`: RLS oculta las reservas ajenas (D15). Si Ana usa `{"estado":"cancelada"}`, obtiene `200`: la reserva queda con `fecha_cancelacion` y el cupo se libera.

`GET /reservas` muestra todas las reservas a admin y recepción, y solo las propias al cliente. Admite los filtros `id_socio`, `id_clase` y `estado`.

## 4. Recepción cobra a Carla (`sp_vender_membresia`)

```bash
ID_CARLA=$(curl -s -G $API/socios -H "$(H $REC)" --data-urlencode q=52100003 | jq '.[0].id_socio')
ID_MENSUAL=$(curl -s -G $API/planes -H "$(H $REC)" --data-urlencode q=Mensual | jq '.[0].id_plan')
curl -s -X POST $API/membresias -H "$(H $REC)" -H 'Content-Type: application/json' \
     -d "{\"id_socio\":$ID_CARLA,\"id_plan\":$ID_MENSUAL,\"metodo_pago\":\"efectivo\"}"
```
`201 {"id_membresia":…, "membresia":{"estado_calculado":"vigente","precio_acordado":135000.0,"total_pagado":135000.0,"saldo_pendiente":0.0,…}, "pago":{"monto":135000.0,"metodo":"efectivo","id_usuario_registro":<id de recepcion>,…}}`.

A partir de ahí, Carla puede reservar el Yoga (`201`).

| Solicitud | Resultado esperado |
|---|---|
| `"metodo_pago":"cheque"` | `422 {"error":"23514","detalle":"El método de pago debe ser efectivo, tarjeta o transferencia."}`. No queda ni membresía ni pago (R06). |
| La misma venta con el token de un cliente | `403 {"error":"42501",…}` |
| Un socio o plan inexistente | `404 {"error":"GY005",…}` |
| Fechas que se cruzan con otra membresía (`fecha_inicio` explícita) | `409 {"error":"23P01",…}` |

`POST /membresias/{id}/cancelar` solo lo puede hacer el admin y responde `200 {"reservas_canceladas":n,…}`. Para recepción responde `403`.

## 5. Estado de cuenta y pagos (`vw_membresias_estado` + `pagos`, con RLS)

```bash
curl -s $API/me/estado-cuenta -H "$(H $ANA)"                 # 200: socio, membresías, pagos, id_membresia_vigente
curl -s $API/socios/$ID_CARLA/estado-cuenta -H "$(H $REC)"   # 200
curl -s $API/socios/$ID_CARLA/estado-cuenta -H "$(H $ANA)"   # 404 (ajeno, R24/D15)
curl -s -G $API/estado-cuenta -H "$(H $ANA)"                 # 200: solo filas de Ana
curl -s -G $API/estado-cuenta -H "$(H $REC)" --data-urlencode estado=por_vencer   # incluye a Bruno
curl -s -G $API/pagos -H "$(H $ANA)"                         # 200: solo pagos de Ana
curl -s -G $API/pagos -H "$(H $ANA)" --data-urlencode id_socio=$ID_CARLA          # 404
```

## 6. Planes: solo el admin cambia precios, y el precio vendido queda congelado (R01, R27)

```bash
curl -s -X PATCH $API/planes/$ID_MENSUAL -H "$(H $REC)" -H 'Content-Type: application/json' -d '{"precio":155250}'
```
`403 {"error":"42501","detalle":"Permiso denegado: su rol no puede realizar esta operación."}`

```bash
curl -s -X PATCH $API/planes/$ID_MENSUAL -H "$(H $ADMIN)" -H 'Content-Type: application/json' -d '{"precio":155250}'
```
`200 {"id_plan":…,"nombre":"Mensual","precio":155250.0,…}`. Es un PATCH parcial y no exige los demás campos.

`GET /socios/$ID_CARLA/estado-cuenta` muestra después `precio_acordado 135000.0` frente a `precio_actual_plan 155250.0`.

| Solicitud | Resultado esperado |
|---|---|
| `{"precio":-5}` | `422 {"error":"23514","detalle":"El precio debe ser mayor que 0."}` |
| `{}` | `422 "No se envió ningún campo para modificar."` |
| `{"precio_acordado":1}` | `422`, campo no permitido |

## 7. CRUD de sedes (admin)

```bash
curl -s -X POST $API/sedes -H "$(H $ADMIN)" -H 'Content-Type: application/json' \
     -d '{"nombre":"Sede Prueba","direccion":"Calle 1","ciudad":"Bogotá"}'
```
`201 {"id_sede":N,…}`. La misma solicitud otra vez devuelve `409 {"error":"23505","detalle":"Ya existe una sede con ese nombre."}`.

```bash
curl -s -X PATCH $API/sedes/N -H "$(H $ADMIN)" -H 'Content-Type: application/json' -d '{"telefono":"6015550199"}'   # 200
curl -s -X DELETE $API/sedes/N -H "$(H $ADMIN)" -w '%{http_code}\n'      # 204
curl -s $API/sedes/N -H "$(H $ADMIN)"                                    # 404
```

| Solicitud | Resultado esperado |
|---|---|
| `DELETE` de "Sede Norte" (tiene clases) | `409 {"error":"23503","detalle":"No se puede eliminar: el registro tiene historia asociada. Use la baja lógica."}` |
| `POST /sedes` como recepción | `403` |

`/planes`, `/actividades`, `/instructores` y `/socios` siguen el mismo patrón: GET de lista con `q`, `limit` y `offset`; GET, PATCH y DELETE por id; y POST.

## 8. Clases (admin) y cancelación (`sp_cancelar_clase`)

```bash
curl -s -X POST $API/clases -H "$(H $ADMIN)" -H 'Content-Type: application/json' -d \
 '{"id_actividad":1,"id_sede":1,"id_instructor":1,"inicio":"2027-01-10T06:00:00","fin":"2027-01-10T07:00:00","cupo_maximo":10}'
```
`201`: devuelve la fila de la vista. Una fecha-hora sin zona se interpreta en America/Bogota. Si el instructor ya tiene otra clase en ese horario, la respuesta es `409 23P01`.

| Solicitud | Resultado esperado |
|---|---|
| `PATCH /clases/$SPIN {"cupo_maximo":1}` con 3 reservas | `409 {"error":"GY003","detalle":"El cupo (1) no puede ser menor que las reservas que ocupan cupo (3)"}` |
| `DELETE /clases/$SPIN` (tiene reservas) | `409 23503` |
| `POST /clases/$SPIN/cancelar {"motivo":"Instructor incapacitado"}` como admin | `200 {"reservas_canceladas":3,…}`. Como recepción responde `403`, y una segunda vez responde `409 GY003`. |

## 9. Usuarios (admin, `sp_crear_usuario`)

```bash
curl -s -X POST $API/usuarios -H "$(H $ADMIN)" -H 'Content-Type: application/json' \
     -d '{"login":"nuevo_api","password":"nuevo12345","rol":"recepcion"}'
```
`201 {"id_usuario":…,"login":"nuevo_api","rol":"recepcion","id_socio":null,"activo":true,…}`. Nunca se devuelve `password_hash`.

| Solicitud | Resultado esperado |
|---|---|
| `"password":"corta"` | `422 {"error":"23514","detalle":"La contraseña debe tener entre 8 y 72 caracteres (máximo 72 bytes)"}` |
| `"rol":"cliente"` sin `id_socio` | `422` |
| Login repetido | `409` |
| Petición hecha por un cliente | `403` |

`PATCH /usuarios/{id} {"activo":false}` desactiva el usuario. Su siguiente login responde `401`, pero un token ya emitido sigue valiendo hasta que vence.
