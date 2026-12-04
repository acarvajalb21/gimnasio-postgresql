"""Utilidades compartidas por las pruebas de QA del gimnasio.

- expect_error: comprueba que un bloque falla con un SQLSTATE concreto y,
  si no, falla nombrando la regla del modelo (R0x / GYxxx) incumplida.
- as_role: ejecuta un bloque como lo haría la API (SET LOCAL ROLE + set_config).
- Datos: construye datos pequeños y propios, con nombres únicos por prueba,
  cuyos totales se pueden calcular a mano.
"""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import psycopg
import pytest
from psycopg import pq, sql

ZONA = "America/Bogota"


# --------------------------------------------------------------------------
# Aserciones de error
# --------------------------------------------------------------------------
@contextmanager
def expect_error(conn, sqlstate, regla: str, detalle: str = ""):
    """El bloque debe fallar con `sqlstate` (str o tupla de str).

    Se ejecuta dentro de un SAVEPOINT, así que la transacción exterior
    sigue utilizable después del error.
    """
    esperados = (sqlstate,) if isinstance(sqlstate, str) else tuple(sqlstate)
    try:
        with conn.transaction():
            yield
    except psycopg.Error as e:
        if e.sqlstate not in esperados:
            pytest.fail(
                f"[{regla}] {detalle}: se esperaba SQLSTATE {'/'.join(esperados)} "
                f"y se obtuvo {e.sqlstate}: {e.diag.message_primary}",
                pytrace=False,
            )
        return
    pytest.fail(
        f"[{regla}] {detalle}: se esperaba error {'/'.join(esperados)} "
        f"pero la operación prosperó",
        pytrace=False,
    )


def check(cond: bool, regla: str, mensaje: str):
    """assert con el nombre de la regla en el mensaje."""
    if not cond:
        pytest.fail(f"[{regla}] {mensaje}", pytrace=False)


# --------------------------------------------------------------------------
# Sesión con rol (igual que la API, sección 7.1)
# --------------------------------------------------------------------------
ROLES = {"admin": "gym_admin", "recepcion": "gym_recepcion", "cliente": "gym_cliente"}


@contextmanager
def as_role(conn, rol: str, id_usuario=None, id_socio=None):
    """SET LOCAL ROLE <rol> y app.id_usuario / app.id_socio locales.

    `rol` puede ser 'admin'/'recepcion'/'cliente' o el nombre del rol PG.
    Al salir sin error se restablece el rol; con error, el SAVEPOINT lo revierte.
    """
    rol_pg = ROLES.get(rol, rol)
    with conn.transaction():
        conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol_pg)))
        conn.execute(
            "SELECT set_config('app.id_usuario', %s, true), set_config('app.id_socio', %s, true)",
            ("" if id_usuario is None else str(id_usuario), "" if id_socio is None else str(id_socio)),
        )
        try:
            yield conn
        finally:
            if conn.info.transaction_status == pq.TransactionStatus.INTRANS:
                conn.execute("RESET ROLE")
                conn.execute(
                    "SELECT set_config('app.id_usuario', '', true), set_config('app.id_socio', '', true)"
                )


def one(conn, query, params=None):
    row = conn.execute(query, params).fetchone()
    return None if row is None else row[0]


def rows(conn, query, params=None):
    return conn.execute(query, params).fetchall()


def hoy_bogota(conn) -> date:
    return one(conn, "SELECT (now() AT TIME ZONE 'America/Bogota')::date")


# --------------------------------------------------------------------------
# Constructor de datos de prueba
# --------------------------------------------------------------------------
class Datos:
    """Inserta datos propios como superusuario (sin RLS; los triggers SÍ actúan).

    Todos los nombres llevan una etiqueta aleatoria, de modo que las pruebas
    pueden repetirse y no chocan con el seed ni entre sí.
    """

    def __init__(self, conn):
        self.conn = conn
        self.tag = uuid.uuid4().hex[:8]
        self.n = 0
        self.hoy: date = hoy_bogota(conn)
        self._sede = None
        self._actividad = None

    # -- utilidades ----------------------------------------------------
    def u(self, base: str) -> str:
        self.n += 1
        return f"{base}{self.tag}{self.n}"

    def one(self, q, p=None):
        return one(self.conn, q, p)

    def dia(self, d) -> date:
        return self.hoy + timedelta(days=d) if isinstance(d, int) else d

    def ts(self, dia, hora: str = "07:00") -> datetime:
        """Instante de la fecha local de Bogotá `dia` (offset int o date) a la hora dada."""
        return self.one(
            "SELECT (%s::date + %s::time) AT TIME ZONE 'America/Bogota'", (self.dia(dia), hora)
        )

    def ahora_mas(self, intervalo: str) -> datetime:
        return self.one("SELECT now() + %s::interval", (intervalo,))

    # -- catálogos -----------------------------------------------------
    def sede(self, nombre=None, ciudad="Ciudad QA", activa=True):
        return self.one(
            "INSERT INTO sedes (nombre, direccion, ciudad, activa) VALUES (%s, 'Calle QA 1', %s, %s) "
            "RETURNING id_sede",
            (nombre or self.u("QA Sede "), ciudad, activa),
        )

    def actividad(self, nombre=None, intensidad="media"):
        return self.one(
            "INSERT INTO actividades (nombre, intensidad) VALUES (%s, %s) RETURNING id_actividad",
            (nombre or self.u("QA Act "), intensidad),
        )

    def instructor(self, nombres="Ines", apellidos=None, activo=True, email=None):
        doc = self.u("I")
        return self.one(
            "INSERT INTO instructores (documento, nombres, apellidos, email, activo) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id_instructor",
            (doc, nombres, apellidos or self.u("Instr"), email or f"{doc.lower()}@qa.test", activo),
        )

    def plan(self, precio=100000, duracion=30, activo=True, nombre=None):
        return self.one(
            "INSERT INTO planes (nombre, precio, duracion_dias, activo) VALUES (%s, %s, %s, %s) "
            "RETURNING id_plan",
            (nombre or self.u("QA Plan "), precio, duracion, activo),
        )

    def socio(self, nombres="Socio", apellidos=None, email=None, activo=True, documento=None):
        doc = documento or self.u("S")
        return self.one(
            "INSERT INTO socios (documento, nombres, apellidos, email, activo) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id_socio",
            (doc, nombres, apellidos or self.u("Apell"), email or f"{doc.lower()}@qa.test", activo),
        )

    # -- clases --------------------------------------------------------
    def default_sede(self):
        if self._sede is None:
            self._sede = self.sede()
        return self._sede

    def default_actividad(self):
        if self._actividad is None:
            self._actividad = self.actividad()
        return self._actividad

    def clase(self, dia=1, hora="07:00", minutos=60, cupo=3, id_instructor=None,
              id_sede=None, id_actividad=None, inicio=None):
        if inicio is None:
            inicio = self.ts(dia, hora)
        fin = inicio + timedelta(minutes=minutos)
        return self.one(
            "INSERT INTO clases (id_actividad, id_sede, id_instructor, inicio, fin, cupo_maximo) "
            "VALUES (%s, %s, %s, %s, %s, %s) RETURNING id_clase",
            (id_actividad or self.default_actividad(), id_sede or self.default_sede(),
             id_instructor or self.instructor(), inicio, fin, cupo),
        )

    def clase_iniciada(self, hace="10 minutes", minutos=60, cupo=3, **kw):
        """Clase cuyo inicio ya pasó (now() - hace) y que aún no termina."""
        return self.clase(inicio=self.ahora_mas(f"-{hace}"), minutos=minutos, cupo=cupo, **kw)

    # -- membresías, pagos, reservas ------------------------------------
    def membresia(self, id_socio, id_plan, inicio):
        """INSERT directo: el trigger fija precio_acordado y fecha_fin (R01, R02)."""
        return self.one(
            "INSERT INTO membresias (id_socio, id_plan, fecha_inicio) VALUES (%s, %s, %s) "
            "RETURNING id_membresia",
            (id_socio, id_plan, self.dia(inicio)),
        )

    def pago(self, id_membresia, monto, metodo="efectivo", referencia=None, id_usuario=None):
        return self.one(
            "INSERT INTO pagos (id_membresia, monto, metodo, referencia, id_usuario_registro) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING id_pago",
            (id_membresia, monto, metodo, referencia, id_usuario),
        )

    def socio_vigente(self, desde=-10, duracion=120, **kw):
        """Socio activo con membresía vigente de `duracion` días desde hoy+desde."""
        s = self.socio(**kw)
        p = self.plan(duracion=duracion)
        self.membresia(s, p, desde)
        return s

    def reserva(self, id_socio, id_clase):
        """INSERT directo: pasa por trg_reservas_validar."""
        return self.one(
            "INSERT INTO reservas (id_socio, id_clase) VALUES (%s, %s) RETURNING id_reserva",
            (id_socio, id_clase),
        )

    def reserva_forzada(self, id_socio, id_clase, estado="confirmada"):
        """Inserta historia sin pasar por los triggers (como el seed, D11)."""
        with self.conn.transaction():
            self.conn.execute("SET LOCAL session_replication_role = replica")
            rid = self.one(
                "INSERT INTO reservas (id_socio, id_clase, estado, fecha_cancelacion) "
                "VALUES (%s, %s, %s, CASE WHEN %s::text = 'cancelada' THEN now() END) "
                "RETURNING id_reserva",
                (id_socio, id_clase, estado, estado),
            )
            self.conn.execute("SET LOCAL session_replication_role = origin")
        return rid

    def usuario(self, rol="cliente", id_socio=None, password="clave1234", login=None):
        login = login or f"qa_{self.tag}_{self.n + 1}"
        self.n += 1
        with as_role(self.conn, "gym_admin"):
            uid = self.one(
                "CALL sp_crear_usuario(%s::varchar, %s::text, %s::varchar, %s::int, NULL)",
                (login, password, rol, id_socio),
            )
        return uid, login

    # -- consultas -----------------------------------------------------
    def ocupadas(self, id_clase):
        """Reservas que ocupan cupo (R10), contadas de forma independiente."""
        return self.one(
            "SELECT count(*) FROM reservas WHERE id_clase = %s "
            "AND estado IN ('confirmada','asistio','no_asistio')",
            (id_clase,),
        )

    def estado_reserva(self, id_reserva):
        return self.conn.execute(
            "SELECT estado, fecha_cancelacion FROM reservas WHERE id_reserva = %s", (id_reserva,)
        ).fetchone()
