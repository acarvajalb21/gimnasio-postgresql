"""Clases: lectura desde vw_ocupacion_clases, CRUD (admin) y cancelación con sp_cancelar_clase."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from psycopg import sql

from .. import esquemas as e
from ..db import sesion
from ..errores import no_encontrado
from .comun import Desplazamiento, IdPath, Limite, UsuarioActual, campos_patch

router = APIRouter(tags=["clases"])

_VISTA = "SELECT * FROM vw_ocupacion_clases"
_FECHA_LOCAL = "(inicio AT TIME ZONE 'America/Bogota')::date"


def _listar(u, fecha, desde, hasta, sede, actividad, estado, futuras, con_cupo, limit, offset):
    cond, params = [], []
    if fecha is not None:
        cond.append(f"{_FECHA_LOCAL} = %s::date"); params.append(fecha)
    if desde is not None:
        cond.append(f"{_FECHA_LOCAL} >= %s::date"); params.append(desde)
    if hasta is not None:
        cond.append(f"{_FECHA_LOCAL} <= %s::date"); params.append(hasta)
    if sede:
        cond.append("sede = %s"); params.append(sede)
    if actividad:
        cond.append("actividad = %s"); params.append(actividad)
    if estado:
        cond.append("estado = %s"); params.append(estado)
    if futuras:
        cond.append("inicio > now()")
    if con_cupo:
        cond.append("cupos_disponibles > 0")
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    with sesion(u) as cur:
        return cur.execute(f"{_VISTA}{where} ORDER BY inicio, id_clase LIMIT %s OFFSET %s",
                           [*params, limit, offset]).fetchall()


def _filtros():
    """Parámetros de consulta comunes a GET /clases y GET /clases/ocupacion."""
    def dep(fecha: Optional[date] = Query(None, description="Día de la clase (hora de Bogotá)"),
            desde: Optional[date] = None, hasta: Optional[date] = None,
            sede: Optional[str] = Query(None, max_length=80, description="Nombre exacto, p. ej. 'Sede Norte'"),
            actividad: Optional[str] = Query(None, max_length=60, description="p. ej. 'Spinning'"),
            estado: Optional[str] = Query(None, max_length=12, description="programada | cancelada"),
            futuras: bool = Query(False, description="Solo clases que aún no inician"),
            con_cupo: bool = Query(False, description="Solo clases con cupos disponibles")):
        return dict(fecha=fecha, desde=desde, hasta=hasta, sede=sede, actividad=actividad,
                    estado=estado, futuras=futuras, con_cupo=con_cupo)
    return dep


Filtros = Depends(_filtros())


@router.get("/clases", summary="Clases con ocupación (vista vw_ocupacion_clases)")
def listar_clases(u: UsuarioActual, f: dict = Filtros, limit: Limite = 200, offset: Desplazamiento = 0):
    return _listar(u, **f, limit=limit, offset=offset)


@router.get("/clases/ocupacion", summary="Alias de GET /clases (ocupación por clase)")
def ocupacion(u: UsuarioActual, f: dict = Filtros, limit: Limite = 200, offset: Desplazamiento = 0):
    return _listar(u, **f, limit=limit, offset=offset)


def _clase_vista(cur, id_clase: int):
    fila = cur.execute(f"{_VISTA} WHERE id_clase = %s", (id_clase,)).fetchone()
    if fila is None:
        raise no_encontrado("La clase")
    return fila


@router.get("/clases/{id}", summary="Una clase con su ocupación")
def obtener_clase(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        return _clase_vista(cur, id)


@router.post("/clases", status_code=status.HTTP_201_CREATED, summary="Programar una clase (admin)")
def crear_clase(datos: e.ClaseIn, u: UsuarioActual):
    d = datos.model_dump()
    with sesion(u) as cur:
        nuevo = cur.execute(
            "INSERT INTO clases (id_actividad, id_sede, id_instructor, inicio, fin, cupo_maximo) "
            "VALUES (%s::int, %s::int, %s::int, %s::timestamptz, %s::timestamptz, %s::smallint) RETURNING id_clase",
            (d["id_actividad"], d["id_sede"], d["id_instructor"], d["inicio"], d["fin"], d["cupo_maximo"]),
        ).fetchone()["id_clase"]
        return _clase_vista(cur, nuevo)


@router.patch("/clases/{id}", summary="Reprogramar o ajustar cupo (admin)",
              description="El cupo no puede bajar de las reservas activas (GY003). "
                          "Para cancelar use POST /clases/{id}/cancelar.")
def modificar_clase(id: IdPath, datos: e.ClasePatch, u: UsuarioActual):
    d = campos_patch(datos)
    consulta = sql.SQL("UPDATE clases SET {} WHERE id_clase = %s RETURNING id_clase").format(
        sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in d))
    with sesion(u) as cur:
        if cur.execute(consulta, [*d.values(), id]).fetchone() is None:
            raise no_encontrado("La clase")
        return _clase_vista(cur, id)


@router.delete("/clases/{id}", status_code=status.HTTP_204_NO_CONTENT, summary="Eliminar clase sin reservas (admin)",
               description="Con reservas (historia) responde 409; use POST /clases/{id}/cancelar.")
def eliminar_clase(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        if cur.execute("DELETE FROM clases WHERE id_clase = %s RETURNING id_clase", (id,)).fetchone() is None:
            raise no_encontrado("La clase")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/clases/{id}/cancelar", summary="Cancelar clase y sus reservas (sp_cancelar_clase, admin)")
def cancelar_clase(id: IdPath, datos: e.CancelarClaseIn, u: UsuarioActual):
    with sesion(u) as cur:
        r = cur.execute("CALL sp_cancelar_clase(%s::int, %s::varchar, NULL)", (id, datos.motivo)).fetchone()
        clase = _clase_vista(cur, id)
    return {"id_clase": id, "reservas_canceladas": r["p_reservas_canceladas"], "clase": clase}
