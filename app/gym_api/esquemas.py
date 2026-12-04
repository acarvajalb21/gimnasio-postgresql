"""Modelos de entrada (Pydantic). Validan tipos, longitudes y campos permitidos.

Las reglas de dominio (precio > 0, cupo 1-200, métodos de pago, roles, formato de
email, transiciones de estado, etc.) NO se duplican aquí: las aplica PostgreSQL
(CHECK, triggers y procedimientos) y la API traduce su error a 422/409. Así la
API y la base se comportan igual. extra='forbid' rechaza campos desconocidos o
que no se pueden modificar (p. ej. precio_acordado, estado de una clase).
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Optional
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

ZONA = ZoneInfo("America/Bogota")

Id = Annotated[int, Field(ge=1, le=2_147_483_647)]
Precio = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]


def _texto(maximo: int, desc: str | None = None, default=...):
    """Texto con longitud máxima. Sin default es obligatorio; los opcionales pasan default=None."""
    return Field(default, max_length=maximo, description=desc)


class Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ------------------------------------------------------------------ auth
class LoginIn(BaseModel):
    login: str = Field(max_length=200)
    password: str = Field(max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    rol: str
    id_socio: Optional[int]
    expira_en_segundos: int


# ------------------------------------------------------------------ catálogos
class SedeIn(Entrada):
    nombre: str = _texto(80)
    direccion: str = _texto(150)
    ciudad: str = _texto(60)
    telefono: Optional[str] = _texto(20, default=None)
    activa: bool = True


class SedePatch(Entrada):
    nombre: Optional[str] = _texto(80, default=None)
    direccion: Optional[str] = _texto(150, default=None)
    ciudad: Optional[str] = _texto(60, default=None)
    telefono: Optional[str] = _texto(20, default=None)
    activa: Optional[bool] = None


class PlanIn(Entrada):
    nombre: str = _texto(60)
    descripcion: Optional[str] = _texto(2000, default=None)
    precio: Precio = Field(description="Precio actual en COP (> 0). Cambiarlo no altera membresías vendidas (R01).")
    duracion_dias: int = Field(ge=-32768, le=32767, description="1 a 730 días")
    activo: bool = True


class PlanPatch(Entrada):
    nombre: Optional[str] = _texto(60, default=None)
    descripcion: Optional[str] = _texto(2000, default=None)
    precio: Optional[Precio] = None
    duracion_dias: Optional[int] = Field(default=None, ge=-32768, le=32767)
    activo: Optional[bool] = None


class ActividadIn(Entrada):
    nombre: str = _texto(60)
    descripcion: Optional[str] = _texto(2000, default=None)
    intensidad: str = _texto(5, "baja | media | alta")


class ActividadPatch(Entrada):
    nombre: Optional[str] = _texto(60, default=None)
    descripcion: Optional[str] = _texto(2000, default=None)
    intensidad: Optional[str] = _texto(5, "baja | media | alta", default=None)


class InstructorIn(Entrada):
    documento: str = _texto(20)
    nombres: str = _texto(60)
    apellidos: str = _texto(60)
    email: str = _texto(120)
    especialidad: Optional[str] = _texto(80, default=None)
    activo: bool = True


class InstructorPatch(Entrada):
    documento: Optional[str] = _texto(20, default=None)
    nombres: Optional[str] = _texto(60, default=None)
    apellidos: Optional[str] = _texto(60, default=None)
    email: Optional[str] = _texto(120, default=None)
    especialidad: Optional[str] = _texto(80, default=None)
    activo: Optional[bool] = None


class SocioIn(Entrada):
    documento: str = _texto(20)
    nombres: str = _texto(60)
    apellidos: str = _texto(60)
    email: str = _texto(120)
    telefono: Optional[str] = _texto(20, default=None)
    fecha_nacimiento: Optional[date] = None
    activo: bool = True


class SocioPatch(Entrada):
    documento: Optional[str] = _texto(20, default=None)
    nombres: Optional[str] = _texto(60, default=None)
    apellidos: Optional[str] = _texto(60, default=None)
    email: Optional[str] = _texto(120, default=None)
    telefono: Optional[str] = _texto(20, default=None)
    fecha_nacimiento: Optional[date] = None
    activo: Optional[bool] = None


# ------------------------------------------------------------------ clases
def _con_zona(v: Optional[datetime]) -> Optional[datetime]:
    """Una fecha-hora sin zona se interpreta como hora de Bogotá (R20)."""
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=ZONA)
    return v


FechaHora = Annotated[datetime, AfterValidator(_con_zona)]


class ClaseIn(Entrada):
    id_actividad: Id
    id_sede: Id
    id_instructor: Id
    inicio: FechaHora = Field(description="ISO 8601; sin zona se asume America/Bogota")
    fin: FechaHora
    cupo_maximo: int = Field(ge=-32768, le=32767, description="1 a 200")


class ClasePatch(Entrada):
    id_actividad: Optional[Id] = None
    id_sede: Optional[Id] = None
    id_instructor: Optional[Id] = None
    inicio: Optional[FechaHora] = None
    fin: Optional[FechaHora] = None
    cupo_maximo: Optional[int] = Field(default=None, ge=-32768, le=32767)


class CancelarClaseIn(Entrada):
    motivo: str = _texto(200, "Obligatorio")


# ------------------------------------------------------------------ reservas
class ReservaIn(Entrada):
    id_socio: Optional[Id] = Field(default=None, description="Opcional para un cliente (se usa el suyo)")
    id_clase: Id


class ReservaPatch(Entrada):
    estado: str = _texto(12, "cancelada | asistio | no_asistio")


# ------------------------------------------------------------------ membresías
class VentaIn(Entrada):
    id_socio: Id
    id_plan: Id
    metodo_pago: str = _texto(15, "efectivo | tarjeta | transferencia")
    referencia: Optional[str] = _texto(60, "Número de transacción (opcional)", default=None)
    fecha_inicio: Optional[date] = Field(
        default=None, description="Si se omite: hoy o el día siguiente al fin de la membresía activa")


# ------------------------------------------------------------------ usuarios
class UsuarioIn(Entrada):
    login: str = _texto(40)
    password: str = Field(max_length=200, description="8 a 72 caracteres", json_schema_extra={"format": "password"})
    rol: str = _texto(10, "admin | recepcion | cliente")
    id_socio: Optional[Id] = Field(default=None, description="Obligatorio solo para rol cliente")

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class RegistroIn(Entrada):
    """Registro público: crea socio + usuario cliente (sp_registrar_cliente)."""
    documento: str = _texto(20)
    nombres: str = _texto(60)
    apellidos: str = _texto(60)
    email: str = _texto(120)
    telefono: Optional[str] = _texto(20, default=None)
    login: str = _texto(40)
    password: str = Field(max_length=200, description="8 a 72 caracteres", json_schema_extra={"format": "password"})

    # Sin recortar: la contraseña se guarda tal cual (como en /auth/login). sp_registrar_cliente
    # y sp_crear_usuario aplican btrim a los demás campos.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)


class UsuarioPatch(Entrada):
    activo: bool
