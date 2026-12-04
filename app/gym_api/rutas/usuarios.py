"""Autenticación (fn_autenticar) y gestión de usuarios (sp_crear_usuario; solo admin)."""
import json

from fastapi import APIRouter, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from .. import esquemas as e
from ..config import config
from ..db import Usuario, conexion_api, sesion
from ..errores import ApiError, no_encontrado
from ..seguridad import emitir_token
from .comun import IdPath, UsuarioActual

router = APIRouter()

_COLUMNAS_USUARIO = "id_usuario, login, rol, id_socio, activo, fecha_creacion"  # nunca password_hash

_LOGIN_DOC = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": {
                "type": "object", "required": ["login", "password"],
                "properties": {"login": {"type": "string"}, "password": {"type": "string", "format": "password"}},
                "example": {"login": "ana", "password": "ana12345"}}},
            "application/x-www-form-urlencoded": {"schema": {
                "type": "object", "required": ["username", "password"],
                "properties": {"username": {"type": "string"}, "password": {"type": "string", "format": "password"}}}},
        },
    }
}


def _credenciales_invalidas() -> ApiError:
    return ApiError(401, "NO_AUTENTICADO", "Credenciales inválidas.", headers={"WWW-Authenticate": "Bearer"})


def _autenticar(login: str, password: str):
    with conexion_api() as cur:  # como gym_api, sin SET ROLE: solo puede ejecutar fn_autenticar
        return cur.execute("SELECT id_usuario, rol, id_socio FROM fn_autenticar(%s::varchar, %s::text)",
                           (login, password)).fetchone()


@router.post("/auth/login", tags=["autenticación"], response_model=e.TokenOut, openapi_extra=_LOGIN_DOC,
             summary="Iniciar sesión (JSON {login, password} o formulario OAuth2 username/password)",
             description="Login sin distinguir mayúsculas. Cualquier fallo responde 401 sin decir la causa (R21).")
async def login(request: Request):
    tipo = request.headers.get("content-type", "").split(";")[0].strip().lower()
    try:
        if tipo == "application/json":
            datos = e.LoginIn.model_validate(json.loads(await request.body() or b"null"))
        elif tipo in ("application/x-www-form-urlencoded", "multipart/form-data"):
            form = await request.form()
            datos = e.LoginIn.model_validate({"login": form.get("username", form.get("login")),
                                              "password": form.get("password")})
        else:
            raise ApiError(422, "VALIDACION", "Envíe JSON {login, password} o un formulario username/password.")
    except ValidationError as err:
        raise RequestValidationError(err.errors())
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ApiError(422, "VALIDACION", "El cuerpo no es JSON válido.")

    # bcrypt solo considera 72 bytes; un login > 40 no puede existir (ck_usuarios_login).
    if len(datos.login) > 40 or len(datos.password.encode("utf-8")) > 72:
        raise _credenciales_invalidas()
    fila = await run_in_threadpool(_autenticar, datos.login, datos.password)
    if fila is None:
        raise _credenciales_invalidas()
    u = Usuario(id_usuario=fila["id_usuario"], rol=fila["rol"], id_socio=fila["id_socio"])
    return e.TokenOut(access_token=emitir_token(u), rol=u.rol, id_socio=u.id_socio,
                      expira_en_segundos=config().token_ttl_minutes * 60)


def _registrar(d: e.RegistroIn):
    # Como gym_api sin rol: solo puede ejecutar sp_registrar_cliente (y fn_autenticar).
    with conexion_api() as cur:
        return cur.execute(
            "CALL sp_registrar_cliente(%s::varchar, %s::varchar, %s::varchar, %s::varchar, %s::varchar, "
            "%s::varchar, %s::text, NULL, NULL)",
            (d.documento, d.nombres, d.apellidos, d.email, d.telefono, d.login, d.password)).fetchone()


@router.post("/auth/registro", tags=["autenticación"], response_model=e.TokenOut, status_code=status.HTTP_201_CREATED,
             summary="Crear cuenta de cliente (sp_registrar_cliente) e iniciar sesión",
             description="Público. Crea el socio y su usuario cliente en una transacción y devuelve un token. "
                         "El socio nace sin membresía: para reservar debe pagarla en recepción (GY002).")
async def registro(datos: e.RegistroIn):
    fila = await run_in_threadpool(_registrar, datos)
    u = Usuario(id_usuario=fila["p_id_usuario"], rol="cliente", id_socio=fila["p_id_socio"])
    return e.TokenOut(access_token=emitir_token(u), rol=u.rol, id_socio=u.id_socio,
                      expira_en_segundos=config().token_ttl_minutes * 60)


@router.get("/auth/yo", tags=["autenticación"], summary="Identidad del token actual")
def yo(u: UsuarioActual):
    return {"id_usuario": u.id_usuario, "rol": u.rol, "id_socio": u.id_socio}


@router.get("/usuarios", tags=["usuarios"], summary="Listar usuarios (admin; sin password_hash)")
def listar_usuarios(u: UsuarioActual):
    with sesion(u) as cur:
        return cur.execute(f"SELECT {_COLUMNAS_USUARIO} FROM usuarios ORDER BY id_usuario").fetchall()


@router.post("/usuarios", tags=["usuarios"], status_code=status.HTTP_201_CREATED,
             summary="Crear usuario (sp_crear_usuario; admin)",
             description="El hash bcrypt se genera en la base. Errores: 422 (23514: contraseña de 8 a 72, rol, "
                         "coherencia rol/socio, formato de login), 409 (23505: login o socio repetido), 404 (GY005).")
def crear_usuario(datos: e.UsuarioIn, u: UsuarioActual):
    with sesion(u) as cur:
        r = cur.execute("CALL sp_crear_usuario(%s::varchar, %s::text, %s::varchar, %s::int, NULL)",
                        (datos.login, datos.password, datos.rol, datos.id_socio)).fetchone()
        return cur.execute(f"SELECT {_COLUMNAS_USUARIO} FROM usuarios WHERE id_usuario = %s",
                           (r["p_id_usuario"],)).fetchone()


@router.patch("/usuarios/{id}", tags=["usuarios"], summary="Activar o desactivar usuario (admin)")
def modificar_usuario(id: IdPath, datos: e.UsuarioPatch, u: UsuarioActual):
    with sesion(u) as cur:
        fila = cur.execute(f"UPDATE usuarios SET activo = %s WHERE id_usuario = %s RETURNING {_COLUMNAS_USUARIO}",
                           (datos.activo, id)).fetchone()
    if fila is None:
        raise no_encontrado("El usuario")
    return fila
