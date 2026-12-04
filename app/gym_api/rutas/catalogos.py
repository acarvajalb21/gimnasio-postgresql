"""CRUD de tablas sencillas: sedes, planes, actividades, instructores y socios.

Quién puede hacer qué lo decide PostgreSQL (GRANT + RLS, modelo 7.2/7.3):
  * sedes, planes, actividades: todos leen; solo admin escribe (recepción/cliente -> 403).
  * instructores: admin escribe; recepción lee; cliente -> 403.
  * socios: admin y recepción leen, crean y editan; solo admin borra; el cliente
    solo ve su propia fila (RLS) y cualquier otra responde 404 (D15).
DELETE solo prospera sin historia; si la hay, la FK RESTRICT da 23503 -> 409.
"""

from typing import Optional

from fastapi import APIRouter, Query, Response, status
from psycopg import sql

from .. import esquemas as e
from ..db import sesion
from ..errores import no_encontrado
from .comun import Desplazamiento, IdPath, Limite, UsuarioActual, campos_patch, patron_like

router = APIRouter()


def registrar_crud(ruta: str, tabla: str, pk: str, Crear, Modificar, etiqueta: str, tag: str,
                   busqueda: tuple[str, ...], orden: str) -> None:
    t, k = sql.Identifier(tabla), sql.Identifier(pk)

    @router.get(f"/{ruta}", tags=[tag], operation_id=f"listar_{ruta}", summary=f"Listar {ruta}")
    def listar(u: UsuarioActual, q: Optional[str] = Query(None, max_length=100, description="Búsqueda parcial"),
               limit: Limite = 100, offset: Desplazamiento = 0):
        where, params = sql.SQL(""), []
        if q:
            where = sql.SQL(" WHERE ") + sql.SQL(" OR ").join(
                sql.SQL("{}::text ILIKE %s").format(sql.Identifier(c)) for c in busqueda)
            params = [patron_like(q)] * len(busqueda)
        consulta = sql.SQL("SELECT * FROM {t}{w} ORDER BY {o}, {k} LIMIT %s OFFSET %s").format(
            t=t, w=where, o=sql.Identifier(orden), k=k)
        with sesion(u) as cur:
            return cur.execute(consulta, [*params, limit, offset]).fetchall()

    @router.get(f"/{ruta}/{{id}}", tags=[tag], operation_id=f"obtener_{ruta}", summary=f"Obtener {etiqueta}")
    def obtener(id: IdPath, u: UsuarioActual):
        with sesion(u) as cur:
            fila = cur.execute(sql.SQL("SELECT * FROM {} WHERE {} = %s").format(t, k), (id,)).fetchone()
        if fila is None:
            raise no_encontrado(etiqueta.capitalize())
        return fila

    @router.post(f"/{ruta}", tags=[tag], operation_id=f"crear_{ruta}", summary=f"Crear {etiqueta}",
                 status_code=status.HTTP_201_CREATED)
    def crear(datos: Crear, u: UsuarioActual):
        d = datos.model_dump()
        consulta = sql.SQL("INSERT INTO {t} ({c}) VALUES ({v}) RETURNING *").format(
            t=t, c=sql.SQL(", ").join(map(sql.Identifier, d)), v=sql.SQL(", ").join(sql.Placeholder() * len(d)))
        with sesion(u) as cur:
            return cur.execute(consulta, list(d.values())).fetchone()

    @router.patch(f"/{ruta}/{{id}}", tags=[tag], operation_id=f"modificar_{ruta}", summary=f"Modificar {etiqueta}")
    def modificar(id: IdPath, datos: Modificar, u: UsuarioActual):
        d = campos_patch(datos)
        consulta = sql.SQL("UPDATE {t} SET {s} WHERE {k} = %s RETURNING *").format(
            t=t, k=k, s=sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in d))
        with sesion(u) as cur:
            fila = cur.execute(consulta, [*d.values(), id]).fetchone()
        if fila is None:
            raise no_encontrado(etiqueta.capitalize())
        return fila

    @router.delete(f"/{ruta}/{{id}}", tags=[tag], operation_id=f"eliminar_{ruta}", summary=f"Eliminar {etiqueta}",
                   status_code=status.HTTP_204_NO_CONTENT,
                   description="Solo si no tiene historia; si la tiene responde 409 y se usa la baja lógica.")
    def eliminar(id: IdPath, u: UsuarioActual):
        with sesion(u) as cur:
            fila = cur.execute(sql.SQL("DELETE FROM {} WHERE {} = %s RETURNING {}").format(t, k, k), (id,)).fetchone()
        if fila is None:
            raise no_encontrado(etiqueta.capitalize())
        return Response(status_code=status.HTTP_204_NO_CONTENT)


registrar_crud("sedes", "sedes", "id_sede", e.SedeIn, e.SedePatch, "la sede", "catálogos",
               ("nombre", "ciudad"), "nombre")
registrar_crud("planes", "planes", "id_plan", e.PlanIn, e.PlanPatch, "el plan", "catálogos",
               ("nombre",), "nombre")
registrar_crud("actividades", "actividades", "id_actividad", e.ActividadIn, e.ActividadPatch, "la actividad",
               "catálogos", ("nombre",), "nombre")
registrar_crud("instructores", "instructores", "id_instructor", e.InstructorIn, e.InstructorPatch,
               "el instructor", "catálogos", ("nombres", "apellidos", "documento"), "apellidos")
registrar_crud("socios", "socios", "id_socio", e.SocioIn, e.SocioPatch, "el socio", "socios",
               ("nombres", "apellidos", "documento", "email"), "id_socio")
