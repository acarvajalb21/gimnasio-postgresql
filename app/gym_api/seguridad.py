"""Tokens JWT (HS256) y dependencia de autenticación."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer

from .config import config
from .db import ROLES_PG, Usuario
from .errores import ApiError

# tokenUrl habilita el botón "Authorize" de /docs (envía formulario OAuth2).
oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

_ALG = "HS256"


def _no_autenticado(detalle: str) -> ApiError:
    return ApiError(401, "NO_AUTENTICADO", detalle, headers={"WWW-Authenticate": "Bearer"})


def emitir_token(u: Usuario) -> str:
    ahora = datetime.now(timezone.utc)
    payload = {
        "sub": str(u.id_usuario),
        "rol": u.rol,
        "id_socio": u.id_socio,
        "iat": ahora,
        "exp": ahora + timedelta(minutes=config().token_ttl_minutes),
    }
    return jwt.encode(payload, config().jwt_secret, algorithm=_ALG)


def usuario_actual(token: str | None = Depends(oauth2)) -> Usuario:
    if not token:
        raise _no_autenticado("Falta el token de acceso (Authorization: Bearer <token>).")
    try:
        p = jwt.decode(token, config().jwt_secret, algorithms=[_ALG],
                       options={"require": ["exp", "sub", "iat"]})
        u = Usuario(id_usuario=int(p["sub"]), rol=str(p["rol"]),
                    id_socio=int(p["id_socio"]) if p.get("id_socio") is not None else None)
    except jwt.ExpiredSignatureError:
        raise _no_autenticado("El token expiró; inicie sesión de nuevo.")
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        raise _no_autenticado("Token inválido.")
    if u.rol not in ROLES_PG or (u.rol == "cliente") != (u.id_socio is not None):
        raise _no_autenticado("Token inválido.")
    return u
