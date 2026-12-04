"""Concurrencia sobre recursos compartidos (R10, R11, R04) con conexiones reales y COMMIT.

Las conexiones se abren como gym_api (si hay GYM_API_PASSWORD) y hacen SET LOCAL ROLE,
igual que la API. Los datos se comprometen en la base exclusiva de pruebas con nombres únicos.
"""
import threading
import time

import psycopg
import pytest
from psycopg import sql

from helpers import Datos, check, one

pytestmark = pytest.mark.concurrencia


def sesion(conn, rol, id_socio=None, id_usuario=None):
    conn.execute(sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(rol)))
    conn.execute("SELECT set_config('app.id_socio', %s, true), set_config('app.id_usuario', %s, true)",
                 ("" if id_socio is None else str(id_socio), "" if id_usuario is None else str(id_usuario)))


def reservar(conn, socio, clase):
    return one(conn, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (socio, clase))


def esperar_bloqueo(monitor, pid, segundos=8.0):
    """True si el backend `pid` queda esperando un bloqueo (pg_stat_activity)."""
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if one(monitor, "SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (pid,)) == "Lock":
            return True
        time.sleep(0.05)
    return False


def en_hilo(fn):
    res = {}

    def run():
        try:
            res["ok"] = fn()
        except psycopg.Error as e:
            res["err"] = e.sqlstate
        except Exception as e:  # pragma: no cover
            res["exc"] = repr(e)

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, res


def test_ultimo_cupo_dos_conexiones(db_commit, role_conn_factory):
    """R10, ejemplo del modelo: cupo 3 con 2 ocupados y dos solicitudes simultáneas.
    La segunda espera el COMMIT de la primera y falla con GY001."""
    d = Datos(db_commit)
    c = d.clase(dia=2, cupo=3)
    for _ in range(2):
        d.reserva(d.socio_vigente(), c)
    s1, s2 = d.socio_vigente(), d.socio_vigente()
    k1, k2 = role_conn_factory(), role_conn_factory()
    pid2 = k2.info.backend_pid
    sesion(k1, "gym_cliente", id_socio=s1)
    sesion(k2, "gym_cliente", id_socio=s2)
    reservar(k1, s1, c)                       # toma el bloqueo, sin COMMIT

    def segunda():
        try:
            rid = reservar(k2, s2, c)
            k2.commit()
            return rid
        except psycopg.Error:
            k2.rollback()
            raise

    th, res = en_hilo(segunda)
    bloqueada = esperar_bloqueo(db_commit, pid2)
    k1.commit()
    th.join(20)
    check(not th.is_alive(), "R10", "la segunda reserva quedó colgada")
    ocupadas = d.ocupadas(c)
    check(ocupadas <= 3, "R10", f"cupo excedido: {ocupadas} reservas ocupan una clase de cupo 3")
    check(res.get("err") == "GY001", "R10/GY001", f"la segunda solicitud debía fallar con GY001; resultado {res}")
    check(ocupadas == 3, "R10", f"debían quedar exactamente 3 ocupadas, hay {ocupadas}")
    check(bloqueada, "R10", "la segunda solicitud no esperó el bloqueo de la clase (falta FOR UPDATE)")


def test_rafaga_de_reservas_no_excede_cupo(db_commit, role_conn_factory):
    """R10: 8 clientes a la vez sobre 3 cupos -> exactamente 3 éxitos y 5 GY001."""
    d = Datos(db_commit)
    c = d.clase(dia=2, cupo=3)
    socios = [d.socio_vigente() for _ in range(8)]
    conns = [role_conn_factory() for _ in socios]
    barrera = threading.Barrier(len(socios))
    resultados = [None] * len(socios)

    def trabajo(i):
        k = conns[i]
        try:
            sesion(k, "gym_cliente", id_socio=socios[i])
            barrera.wait(10)
            reservar(k, socios[i], c)
            k.commit()
            resultados[i] = "ok"
        except psycopg.Error as e:
            k.rollback()
            resultados[i] = e.sqlstate

    hilos = [threading.Thread(target=trabajo, args=(i,), daemon=True) for i in range(len(socios))]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(30)
    ok = resultados.count("ok")
    check(d.ocupadas(c) <= 3, "R10", f"cupo excedido con concurrencia: {d.ocupadas(c)} > 3; resultados {resultados}")
    check(ok == 3 and resultados.count("GY001") == 5, "R10/GY001", f"esperado 3 ok + 5 GY001; obtenido {resultados}")


def test_bajar_cupo_mientras_alguien_reserva(db_commit, role_conn_factory):
    """R11 + concurrencia: una reserva sin confirmar y un UPDATE de cupo simultáneo.
    El UPDATE espera y, al ver la reserva ya comprometida, falla con GY003."""
    d = Datos(db_commit)
    c = d.clase(dia=2, cupo=2)
    d.reserva(d.socio_vigente(), c)
    s = d.socio_vigente()
    k1, k2 = role_conn_factory(), role_conn_factory()
    pid2 = k2.info.backend_pid
    sesion(k1, "gym_cliente", id_socio=s)
    sesion(k2, "gym_admin")
    reservar(k1, s, c)

    def bajar():
        try:
            k2.execute("UPDATE clases SET cupo_maximo = 1 WHERE id_clase = %s", (c,))
            k2.commit()
        except psycopg.Error:
            k2.rollback()
            raise

    th, res = en_hilo(bajar)
    esperar_bloqueo(db_commit, pid2)
    k1.commit()
    th.join(20)
    cupo = one(db_commit, "SELECT cupo_maximo FROM clases WHERE id_clase=%s", (c,))
    check(d.ocupadas(c) <= cupo, "R11", f"quedaron {d.ocupadas(c)} ocupadas con cupo {cupo}")
    check(res.get("err") == "GY003", "R11/GY003", f"el UPDATE de cupo debía fallar con GY003; resultado {res}")


def test_reservar_mientras_se_baja_el_cupo(db_commit, role_conn_factory):
    """R10/R11 en el otro orden: el admin baja el cupo a 1 (sin COMMIT); una reserva espera y
    luego ve cupo 1 con 1 ocupado -> GY001."""
    d = Datos(db_commit)
    c = d.clase(dia=2, cupo=3)
    d.reserva(d.socio_vigente(), c)
    s = d.socio_vigente()
    k1, k2 = role_conn_factory(), role_conn_factory()
    pid2 = k2.info.backend_pid
    sesion(k1, "gym_admin")
    sesion(k2, "gym_cliente", id_socio=s)
    k1.execute("UPDATE clases SET cupo_maximo = 1 WHERE id_clase = %s", (c,))

    def reserva():
        try:
            rid = reservar(k2, s, c)
            k2.commit()
            return rid
        except psycopg.Error:
            k2.rollback()
            raise

    th, res = en_hilo(reserva)
    esperar_bloqueo(db_commit, pid2)
    k1.commit()
    th.join(20)
    check(d.ocupadas(c) == 1, "R10", f"ocupadas {d.ocupadas(c)} con cupo 1")
    check(res.get("err") == "GY001", "R10/GY001", f"la reserva debía fallar con GY001; resultado {res}")


def test_dos_ventas_simultaneas_mismo_socio(db_commit, role_conn_factory):
    """R04/R06 con concurrencia: dos cajas venden a la vez al mismo socio (fecha automática).
    Invariante: nunca quedan membresías no canceladas solapadas y cada una tiene su pago.
    Se acepta (1 éxito + 23P01) o (2 éxitos con rangos consecutivos)."""
    d = Datos(db_commit)
    p = d.plan(duracion=30)
    s = d.socio()
    urec, _ = d.usuario("recepcion")
    k1, k2 = role_conn_factory(), role_conn_factory()
    pid2 = k2.info.backend_pid
    for k in (k1, k2):
        sesion(k, "gym_recepcion", id_usuario=urec)
    vender = "CALL sp_vender_membresia(%s::int, %s::int, 'efectivo', NULL, NULL, NULL)"
    k1.execute(vender, (s, p))

    def segunda():
        try:
            k2.execute(vender, (s, p))
            k2.commit()
            return "ok"
        except psycopg.Error:
            k2.rollback()
            raise

    th, res = en_hilo(segunda)
    esperar_bloqueo(db_commit, pid2, 3)
    k1.commit()
    th.join(20)
    filas = db_commit.execute("""SELECT fecha_inicio, fecha_fin,
                                        (SELECT count(*) FROM pagos pg WHERE pg.id_membresia = m.id_membresia)
                                 FROM membresias m WHERE id_socio = %s AND estado <> 'cancelada'
                                 ORDER BY fecha_inicio""", (s,)).fetchall()
    for a, b in zip(filas, filas[1:]):
        check(b[0] > a[1], "R04", f"membresías solapadas tras ventas simultáneas: {filas}")
    check(all(f[2] == 1 for f in filas), "R06", f"cada membresía debe tener exactamente 1 pago: {filas}")
    check(res.get("err") == "23P01" or (res.get("ok") == "ok" and len(filas) == 2), "R04",
          f"resultado inesperado de la segunda venta {res}; membresías {filas}")
