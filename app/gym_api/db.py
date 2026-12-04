"""Acceso a PostgreSQL: pool de conexiones como gym_api y sesión por petición.

Patrón de seguridad (modelo 7.1): gym_api no tiene privilegios propios sobre
tablas. Cada petición autenticada abre UNA transacción READ COMMITTED y en ella:
    SET LOCAL ROLE gym_<rol>          (rol tomado de un mapa fijo, nunca del input)
    set_config('app.id_usuario', ..., true), set_config('app.id_socio', ..., true)
Ambos son locales a la transacción: al terminar, la conexión vuelve al pool
sin rol ni contexto, así que el pool es seguro.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Iterator

from psycopg import Connection, IsolationLevel, sql
from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import config

# Único lugar donde se decide qué rol de PostgreSQL asume la API.
ROLES_PG = {"admin": "gym_admin", "recepcion": "gym_recepcion", "cliente": "gym_cliente"}

_pool: ConnectionPool | None = None


@dataclass(frozen=True)
class Usuario:
    id_usuario: int
    rol: str                 # 'admin' | 'recepcion' | 'cliente'
    id_socio: int | None     # solo para cliente


def _configurar(conn: Connection) -> None:
    conn.isolation_level = IsolationLevel.READ_COMMITTED  # el trigger de cupo lo exige (6.4)


def conninfo(application_name: str = "gym_api", **extra) -> str:
    c = config()
    return make_conninfo(
        host=c.db_host, port=c.db_port, dbname=c.db_name, user=c.db_user,
        password=c.db_password, application_name=application_name, connect_timeout=5, **extra,
    )


def abrir_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo(options="-c statement_timeout=15000"), min_size=1, max_size=10, timeout=10, open=False,
            kwargs={"autocommit": True}, configure=_configurar, name="gym_api",
        )
        # wait=False: la API arranca aunque la BD aún no acepte conexiones;
        # el pool reintenta en segundo plano y /health lo refleja.
        _pool.open(wait=False)
    return _pool


def cerrar_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def conexion_api(timeout: float | None = None) -> Iterator:
    """Cursor como gym_api SIN rol (solo para fn_autenticar y /health)."""
    with abrir_pool().connection(timeout=timeout) as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cur:
                yield cur


@contextmanager
def sesion(usuario: Usuario) -> Iterator:
    """Cursor dentro de una transacción con el rol y el contexto del usuario.

    Si el bloque lanza una excepción, la transacción completa se revierte
    (incluidos los CALL: los procedimientos no hacen COMMIT interno, D8).
    """
    rol_pg = ROLES_PG[usuario.rol]  # KeyError imposible: el token se valida antes
    id_socio = str(usuario.id_socio) if usuario.rol == "cliente" and usuario.id_socio else ""
    with abrir_pool().connection() as conn:
        with conn.transaction():
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol_pg)))
                cur.execute(
                    "SELECT set_config('app.id_usuario', %s, true), set_config('app.id_socio', %s, true)",
                    (str(usuario.id_usuario), id_socio),
                )
                yield cur
