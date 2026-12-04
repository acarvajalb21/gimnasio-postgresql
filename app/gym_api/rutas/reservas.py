"""Reservas: sp_reservar_clase para crear y UPDATE de estado para cancelar o marcar asistencia.

Las reglas (cupo, vigencia, solapamiento, transiciones, quién puede qué) las
aplican trg_reservas_validar, los GRANT y RLS. El cliente solo ve sus reservas:
una ajena responde 404 (D15).
"""
from typing import Optional

from fastapi import APIRouter, Query, status

from .. import esquemas as e
from ..db import sesion
from ..errores import ApiError, no_encontrado
from .comun import Desplazamiento, IdPath, Limite, UsuarioActual

router = APIRouter(tags=["reservas"])

_SELECT = """
SELECT r.id_reserva, r.id_socio, r.id_clase, r.estado, r.fecha_reserva, r.fecha_cancelacion,
       a.nombre AS actividad, s.nombre AS sede, c.inicio, c.fin, c.estado AS estado_clase
  FROM reservas r
  JOIN clases c      ON c.id_clase = r.id_clase
  JOIN actividades a ON a.id_actividad = c.id_actividad
  JOIN sedes s       ON s.id_sede = c.id_sede
"""


def _reserva(cur, id_reserva: int):
    fila = cur.execute(_SELECT + " WHERE r.id_reserva = %s", (id_reserva,)).fetchone()
    if fila is None:
        raise no_encontrado("La reserva")
    return fila


@router.get("/reservas", summary="Reservas visibles para el rol (cliente: solo las suyas)")
def listar_reservas(u: UsuarioActual,
                    id_socio: Optional[int] = Query(None, ge=1, le=2_147_483_647),
                    id_clase: Optional[int] = Query(None, ge=1, le=2_147_483_647),
                    estado: Optional[str] = Query(None, max_length=12),
                    limit: Limite = 200, offset: Desplazamiento = 0):
    cond, params = [], []
    for col, val in (("r.id_socio", id_socio), ("r.id_clase", id_clase), ("r.estado", estado)):
        if val is not None:
            cond.append(f"{col} = %s"); params.append(val)
    where = (" WHERE " + " AND ".join(cond)) if cond else ""
    with sesion(u) as cur:
        return cur.execute(_SELECT + where + " ORDER BY c.inicio DESC, r.id_reserva LIMIT %s OFFSET %s",
                           [*params, limit, offset]).fetchall()


@router.get("/reservas/{id}", summary="Una reserva")
def obtener_reserva(id: IdPath, u: UsuarioActual):
    with sesion(u) as cur:
        return _reserva(cur, id)


@router.post("/reservas", status_code=status.HTTP_201_CREATED, summary="Reservar cupo (sp_reservar_clase)",
             description="Admin y recepción reservan para cualquier socio; un cliente solo para sí "
                         "(si omite id_socio se usa el suyo; otro socio -> 403 GY008). "
                         "Errores 409: GY001 sin cupo, GY002 sin membresía vigente, GY003 clase cancelada o "
                         "pasada, GY004 cruce de horario, GY006 socio inactivo, 23505 reserva repetida.")
def crear_reserva(datos: e.ReservaIn, u: UsuarioActual):
    id_socio = datos.id_socio
    if id_socio is None:
        if u.rol != "cliente":
            raise ApiError(422, "VALIDACION", "id_socio es obligatorio para admin y recepción.")
        id_socio = u.id_socio
    with sesion(u) as cur:
        r = cur.execute("CALL sp_reservar_clase(%s::int, %s::int, NULL)", (id_socio, datos.id_clase)).fetchone()
        return _reserva(cur, r["p_id_reserva"])


@router.patch("/reservas/{id}", summary="Cancelar reserva o marcar asistencia",
              description="estado: cancelada (antes del inicio), asistio / no_asistio (admin y recepción, "
                          "desde el inicio). Un cliente solo cancela las suyas; marcar asistencia -> 403.")
def modificar_reserva(id: IdPath, datos: e.ReservaPatch, u: UsuarioActual):
    with sesion(u) as cur:
        fila = cur.execute("UPDATE reservas SET estado = %s WHERE id_reserva = %s RETURNING id_reserva",
                           (datos.estado, id)).fetchone()
        if fila is None:  # inexistente u oculta por RLS (D15)
            raise no_encontrado("La reserva")
        return _reserva(cur, id)
