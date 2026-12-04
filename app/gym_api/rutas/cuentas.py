"""Membresías (sp_vender_membresia, sp_cancelar_membresia), estado de cuenta y pagos.

Estado de cuenta = vista vw_membresias_estado (security_invoker, respeta RLS) +
tabla pagos (RLS). Un cliente solo ve lo suyo; consultar otro socio -> 404 (R24, D15).
"""
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Query, status

from .. import esquemas as e
from ..db import sesion
from ..errores import ApiError, no_encontrado
from .comun import Desplazamiento, IdPath, Limite, UsuarioActual

router = APIRouter()

_PAGOS = """
SELECT p.id_pago, p.id_membresia, m.id_socio, pl.nombre AS plan, p.monto, p.metodo, p.referencia,
       p.fecha_pago, p.id_usuario_registro
  FROM pagos p
  JOIN membresias m ON m.id_membresia = p.id_membresia
  JOIN planes pl    ON pl.id_plan = m.id_plan
"""

_ID = Query(None, ge=1, le=2_147_483_647)


def _exigir_socio_visible(cur, id_socio: int) -> dict:
    socio = cur.execute(
        "SELECT id_socio, documento, nombres, apellidos, email, activo FROM socios WHERE id_socio = %s",
        (id_socio,)).fetchone()
    if socio is None:
        raise no_encontrado("El socio")
    return socio


def _membresia(cur, id_membresia: int):
    fila = cur.execute("SELECT * FROM vw_membresias_estado WHERE id_membresia = %s", (id_membresia,)).fetchone()
    if fila is None:
        raise no_encontrado("La membresía")
    return fila


def _estado_cuenta(cur, id_socio: int) -> dict:
    socio = _exigir_socio_visible(cur, id_socio)
    membresias = cur.execute(
        "SELECT * FROM vw_membresias_estado WHERE id_socio = %s ORDER BY fecha_inicio DESC, id_membresia DESC",
        (id_socio,)).fetchall()
    pagos = cur.execute(_PAGOS + " WHERE m.id_socio = %s ORDER BY p.fecha_pago DESC, p.id_pago DESC",
                        (id_socio,)).fetchall()
    vigente = cur.execute("SELECT fn_membresia_vigente(%s::int) AS id", (id_socio,)).fetchone()["id"]
    return {
        "socio": socio,
        "id_membresia_vigente": vigente,
        "total_pagado": sum((p["monto"] for p in pagos), Decimal("0")),
        "membresias": membresias,
        "pagos": pagos,
    }


# ------------------------------------------------------------------ membresías
@router.post("/membresias", status_code=status.HTTP_201_CREATED, tags=["membresías"],
             summary="Vender membresía con su pago (sp_vender_membresia; admin y recepción)",
             description="El precio y la fecha de fin los congela la base (R01, R02). Sin fecha_inicio: hoy o el "
                         "día siguiente al fin de la membresía activa. Errores: 404 GY005, 409 GY006/23P01/23505, "
                         "422 23514 (método de pago inválido: no queda ni membresía ni pago, R06), 403 cliente.")
def vender_membresia(datos: e.VentaIn, u: UsuarioActual):
    with sesion(u) as cur:
        r = cur.execute(
            "CALL sp_vender_membresia(%s::int, %s::int, %s::varchar, %s::varchar, %s::date, NULL)",
            (datos.id_socio, datos.id_plan, datos.metodo_pago, datos.referencia, datos.fecha_inicio)).fetchone()
        id_m = r["p_id_membresia"]
        membresia = _membresia(cur, id_m)
        pago = cur.execute(_PAGOS + " WHERE p.id_membresia = %s ORDER BY p.id_pago", (id_m,)).fetchone()
    return {"id_membresia": id_m, "membresia": membresia, "pago": pago}


@router.get("/membresias/{id}", tags=["membresías"], summary="Una membresía (vw_membresias_estado)")
def obtener_membresia(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        return _membresia(cur, id)


@router.post("/membresias/{id}/cancelar", tags=["membresías"],
             summary="Cancelar membresía y liberar reservas no cubiertas (sp_cancelar_membresia; admin)")
def cancelar_membresia(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        r = cur.execute("CALL sp_cancelar_membresia(%s::int, NULL)", (id,)).fetchone()
        membresia = _membresia(cur, id)
    return {"id_membresia": id, "reservas_canceladas": r["p_reservas_canceladas"], "membresia": membresia}


# ------------------------------------------------------------------ estado de cuenta
@router.get("/estado-cuenta", tags=["estado de cuenta"],
            summary="Filas de vw_membresias_estado visibles para el rol",
            description="Cliente: solo las suyas (id_socio ajeno -> 404). Admin/recepción: todas, filtrables "
                        "por id_socio y estado (vigente, por_vencer, vencida, futura, cancelada).")
def listar_estado_cuenta(u: UsuarioActual, id_socio: Optional[int] = _ID,
                         estado: Optional[str] = Query(None, max_length=10),
                         limit: Limite = 200, offset: Desplazamiento = 0):
    cond, params = [], []
    with sesion(u) as cur:
        if id_socio is not None:
            _exigir_socio_visible(cur, id_socio)
            cond.append("id_socio = %s"); params.append(id_socio)
        if estado:
            cond.append("estado_calculado = %s"); params.append(estado)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        return cur.execute(
            f"SELECT * FROM vw_membresias_estado{where} ORDER BY socio, fecha_inicio DESC LIMIT %s OFFSET %s",
            [*params, limit, offset]).fetchall()


@router.get("/socios/{id}/estado-cuenta", tags=["estado de cuenta"],
            summary="Estado de cuenta de un socio: membresías, pagos y membresía vigente")
def estado_cuenta_socio(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        return _estado_cuenta(cur, id)


@router.get("/me/estado-cuenta", tags=["estado de cuenta"], summary="Estado de cuenta propio (cliente)")
def estado_cuenta_propio(u: UsuarioActual):
    if u.id_socio is None:
        raise ApiError(404, "NO_ENCONTRADO", "El usuario no está vinculado a un socio.")
    with sesion(u) as cur:
        return _estado_cuenta(cur, u.id_socio)


@router.get("/pagos", tags=["estado de cuenta"], summary="Pagos visibles para el rol (cliente: solo los suyos)")
def listar_pagos(u: UsuarioActual, id_socio: Optional[int] = _ID, id_membresia: Optional[int] = _ID,
                 limit: Limite = 200, offset: Desplazamiento = 0):
    cond, params = [], []
    with sesion(u) as cur:
        if id_socio is not None:
            _exigir_socio_visible(cur, id_socio)
            cond.append("m.id_socio = %s"); params.append(id_socio)
        if id_membresia is not None:
            cond.append("p.id_membresia = %s"); params.append(id_membresia)
        where = (" WHERE " + " AND ".join(cond)) if cond else ""
        return cur.execute(_PAGOS + where + " ORDER BY p.fecha_pago DESC, p.id_pago DESC LIMIT %s OFFSET %s",
                           [*params, limit, offset]).fetchall()
