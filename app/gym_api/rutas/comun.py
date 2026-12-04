"""Utilidades compartidas por los routers."""
from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Path, Query

from ..db import Usuario
from ..errores import ApiError
from ..seguridad import usuario_actual

UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]
IdPath = Annotated[int, Path(ge=1, le=2_147_483_647)]
Limite = Annotated[int, Query(ge=1, le=500, description="Máximo de filas")]
Desplazamiento = Annotated[int, Query(ge=0, le=1_000_000)]


def patron_like(texto: str) -> str:
    """Patrón ILIKE literal: escapa los comodines que envía el usuario."""
    t = texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{t}%"


def campos_patch(modelo) -> dict:
    datos = modelo.model_dump(exclude_unset=True)
    if not datos:
        raise ApiError(422, "VALIDACION", "No se envió ningún campo para modificar.")
    return datos
