"""Traducción de errores a respuestas HTTP (catálogo 6.5 del modelo).

Toda respuesta de error tiene la forma {"error": <código>, "detalle": <mensaje>}.
<código> es el SQLSTATE cuando el error viene de PostgreSQL (GY001, 23505, ...)
o un código propio de la API (NO_AUTENTICADO, VALIDACION, ...).

Nunca se devuelven trazas, SQL, nombres de tablas ni credenciales:
  * Los mensajes escritos por nosotros con RAISE en PL/pgSQL (diag.source_function
    = 'exec_stmt_raise') están en español y son seguros: se devuelven tal cual.
  * Los mensajes nativos de PostgreSQL (en inglés, con nombres internos y valores
    en diag.message_detail) se sustituyen por un texto propio según la
    restricción violada o, si no se conoce, por uno genérico del SQLSTATE.
"""
from __future__ import annotations

import logging

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("gym_api")


class ApiError(Exception):
    """Error de la API con código HTTP y código propio."""

    def __init__(self, status: int, error: str, detalle: str, headers: dict | None = None):
        self.status, self.error, self.detalle, self.headers = status, error, detalle, headers


def no_encontrado(recurso: str) -> ApiError:
    return ApiError(404, "NO_ENCONTRADO", f"{recurso} no existe o no es visible para su rol.")


# SQLSTATE -> HTTP (tabla 6.5). 23503 se resuelve aparte (409 al borrar, 404 si falta el padre).
HTTP_POR_SQLSTATE = {
    "GY001": 409, "GY002": 409, "GY003": 409, "GY004": 409, "GY005": 404,
    "GY006": 409, "GY007": 409, "GY008": 403,
    "42501": 403, "23505": 409, "23P01": 409, "23514": 422, "23502": 422,
    "40001": 409, "40P01": 409, "55P03": 409, "57014": 503,
}

MENSAJE_GENERICO = {
    "42501": "Permiso denegado: su rol no puede realizar esta operación.",
    "23505": "Ya existe un registro con esos datos.",
    "23P01": "La operación se solapa con otro registro existente.",
    "23514": "Algún valor no cumple las reglas del dominio.",
    "23502": "Falta un valor obligatorio.",
    "40001": "Conflicto de concurrencia; reintente la operación.",
    "40P01": "Conflicto de concurrencia; reintente la operación.",
    "55P03": "El recurso está bloqueado por otra operación; reintente.",
    "57014": "La operación tardó demasiado y fue cancelada.",
}

# Mensajes por nombre de restricción (los nombres son estables, ver 02_schema.sql).
MENSAJE_RESTRICCION = {
    "uq_sedes_nombre": "Ya existe una sede con ese nombre.",
    "uq_planes_nombre": "Ya existe un plan con ese nombre.",
    "uq_actividades_nombre": "Ya existe una actividad con ese nombre.",
    "uq_socios_documento": "Ya existe un socio con ese documento.",
    "uq_socios_email": "Ya existe un socio con ese email.",
    "uq_instructores_documento": "Ya existe un instructor con ese documento.",
    "uq_instructores_email": "Ya existe un instructor con ese email.",
    "uq_usuarios_login": "Ya existe un usuario con ese login.",
    "uq_usuarios_socio": "El socio ya tiene un usuario de acceso.",
    "uq_pagos_referencia": "La referencia de pago ya fue registrada.",
    "uq_reservas_socio_clase_activa": "El socio ya tiene una reserva activa en esta clase.",
    "ex_membresias_sin_solape": "El socio ya tiene una membresía no cancelada que se cruza con esas fechas.",
    "ex_clases_instructor_sin_choque": "El instructor ya tiene una clase programada que se cruza en horario.",
    "ck_sedes_nombre_no_vacio": "El nombre de la sede no puede estar vacío.",
    "ck_planes_nombre_no_vacio": "El nombre del plan no puede estar vacío.",
    "ck_planes_precio": "El precio debe ser mayor que 0.",
    "ck_planes_duracion": "La duración debe estar entre 1 y 730 días.",
    "ck_socios_nombres_no_vacios": "Nombres y apellidos no pueden estar vacíos.",
    "ck_socios_email": "El email no tiene un formato válido.",
    "ck_socios_fecha_nacimiento": "La fecha de nacimiento debe ser posterior a 1900-01-01.",
    "ck_instructores_nombres_no_vacios": "Nombres y apellidos no pueden estar vacíos.",
    "ck_instructores_email": "El email no tiene un formato válido.",
    "ck_actividades_nombre_no_vacio": "El nombre de la actividad no puede estar vacío.",
    "ck_actividades_intensidad": "La intensidad debe ser baja, media o alta.",
    "ck_usuarios_login": "El login debe tener de 3 a 40 caracteres: letras, números, punto, guion o guion bajo.",
    "ck_usuarios_rol": "Rol inválido.",
    "ck_usuarios_rol_socio": "El rol cliente exige id_socio y los roles admin y recepcion no lo admiten.",
    "ck_pagos_metodo": "El método de pago debe ser efectivo, tarjeta o transferencia.",
    "ck_pagos_monto": "El monto debe ser mayor que 0.",
    "ck_clases_horario": "El fin debe ser posterior al inicio y la clase no puede durar más de 4 horas.",
    "ck_clases_cupo": "El cupo máximo debe estar entre 1 y 200.",
    "ck_clases_estado": "Estado de clase inválido.",
    "ck_clases_motivo": "Una clase cancelada exige motivo (use POST /clases/{id}/cancelar).",
    "ck_reservas_estado": "Estado de reserva inválido.",
    "fk_clases_actividad": "La actividad indicada no existe.",
    "fk_clases_sede": "La sede indicada no existe.",
    "fk_clases_instructor": "El instructor indicado no existe.",
    "fk_usuarios_socio": "El socio indicado no existe.",
    "fk_membresias_socio": "El socio indicado no existe.",
    "fk_membresias_plan": "El plan indicado no existe.",
    "fk_reservas_socio": "El socio indicado no existe.",
    "fk_reservas_clase": "La clase indicada no existe.",
}


def _cuerpo(error: str, detalle: str, **extra) -> dict:
    return {"error": error, "detalle": detalle, **extra}


def respuesta_pg(e: psycopg.Error, metodo: str) -> JSONResponse:
    estado = e.sqlstate or ""
    diag = e.diag
    restriccion = diag.constraint_name
    propio = diag.source_function == "exec_stmt_raise"

    if estado == "23503":
        if metodo == "DELETE":
            return JSONResponse(status_code=409, content=_cuerpo(
                estado, "No se puede eliminar: el registro tiene historia asociada. Use la baja lógica."))
        return JSONResponse(status_code=404, content=_cuerpo(
            estado, MENSAJE_RESTRICCION.get(restriccion or "", "Un recurso referenciado no existe.")))

    if estado in HTTP_POR_SQLSTATE:
        if propio and diag.message_primary:
            detalle = diag.message_primary
        else:
            detalle = MENSAJE_RESTRICCION.get(restriccion or "") or MENSAJE_GENERICO.get(
                estado, "La operación no está permitida.")
        return JSONResponse(status_code=HTTP_POR_SQLSTATE[estado], content=_cuerpo(estado, detalle))

    if estado.startswith("22"):  # data exception: valor fuera de rango, formato, etc.
        return JSONResponse(status_code=422, content=_cuerpo(estado, "Algún valor tiene un formato o rango inválido."))

    if isinstance(e, psycopg.OperationalError) or estado.startswith("08"):
        log.warning("Base de datos no disponible: %s", estado or type(e).__name__)
        return JSONResponse(status_code=503, content=_cuerpo(
            "SERVICIO_NO_DISPONIBLE", "La base de datos no está disponible; reintente."))

    log.exception("Error de base de datos no mapeado (SQLSTATE %s)", estado, exc_info=e)
    return JSONResponse(status_code=500, content=_cuerpo("ERROR_INTERNO", "Error interno del servidor."))


def registrar(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, e: ApiError):
        return JSONResponse(status_code=e.status, content=_cuerpo(e.error, e.detalle), headers=e.headers)

    @app.exception_handler(psycopg.Error)
    async def _pg_error(request: Request, e: psycopg.Error):
        return respuesta_pg(e, request.method)

    @app.exception_handler(PoolTimeout)
    async def _pool_timeout(request: Request, e: PoolTimeout):
        return JSONResponse(status_code=503, content=_cuerpo(
            "SERVICIO_NO_DISPONIBLE", "La base de datos no está disponible; reintente."))

    @app.exception_handler(RequestValidationError)
    async def _validacion(request: Request, e: RequestValidationError):
        # Sin 'input' ni 'ctx': no se reflejan valores enviados (p. ej. contraseñas).
        campos = [
            {"campo": ".".join(str(p) for p in err.get("loc", ()) if p != "body"), "mensaje": err.get("msg", "")}
            for err in e.errors()
        ]
        return JSONResponse(status_code=422, content=_cuerpo(
            "VALIDACION", "La solicitud tiene datos inválidos.", campos=campos))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, e: StarletteHTTPException):
        codigos = {401: "NO_AUTENTICADO", 403: "PERMISO_DENEGADO", 404: "NO_ENCONTRADO", 405: "METODO_NO_PERMITIDO"}
        detalle = e.detail if isinstance(e.detail, str) else "Error en la solicitud."
        if e.status_code == 404 and detalle == "Not Found":
            detalle = "Ruta no encontrada."
        elif e.status_code == 405:
            detalle = "Método no permitido en esta ruta."
        return JSONResponse(status_code=e.status_code, content=_cuerpo(
            codigos.get(e.status_code, f"HTTP_{e.status_code}"), detalle), headers=getattr(e, "headers", None))

    @app.exception_handler(Exception)
    async def _interno(request: Request, e: Exception):
        log.exception("Error no controlado", exc_info=e)
        return JSONResponse(status_code=500, content=_cuerpo("ERROR_INTERNO", "Error interno del servidor."))
