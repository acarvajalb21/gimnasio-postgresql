"""Demostración de la sección 9 del modelo, paso a paso, sobre los datos del SEED.

Todo ocurre en una transacción que se revierte: el seed queda intacto y la prueba se repite.
Estas pruebas DEPENDEN DEL SEED (marca `seed`).
"""
from datetime import timedelta

import psycopg
import pytest

from helpers import as_role, check, expect_error, hoy_bogota, one, rows

pytestmark = pytest.mark.seed

DEMO = [("admin", "admin123", "admin"), ("recepcion", "recepcion123", "recepcion"),
        ("ana", "ana12345", "cliente"), ("bruno", "bruno123", "cliente"), ("carla", "carla123", "cliente")]


@pytest.fixture
def demo(db):
    u = {r[0]: (r[1], r[2]) for r in rows(db, "SELECT login, id_usuario, id_socio FROM usuarios WHERE login IN "
                                              "('admin','recepcion','ana','bruno','carla')")}
    if len(u) < 5:
        pytest.skip(f"seed sin los 5 usuarios demo (hay {sorted(u)})")
    hoy = hoy_bogota(db)
    spin = rows(db, """SELECT id_clase, cupo_maximo, reservas_activas, cupos_disponibles FROM vw_ocupacion_clases
                       WHERE actividad = 'Spinning' AND sede = 'Sede Norte' AND estado = 'programada'
                         AND (inicio AT TIME ZONE 'America/Bogota')::date = %s""", (hoy + timedelta(days=1),))
    check(len(spin) == 1, "Sección 9", f"debe haber 1 Spinning mañana en Sede Norte; hay {spin}")
    otra = one(db, """SELECT id_clase FROM vw_ocupacion_clases
                      WHERE estado = 'programada' AND inicio > now() AND cupos_disponibles > 0 AND id_clase <> %s
                        AND (inicio AT TIME ZONE 'America/Bogota')::date BETWEEN %s AND %s
                      ORDER BY inicio LIMIT 1""", (spin[0][0], hoy, hoy + timedelta(days=25)))
    check(otra is not None, "Sección 9", "el seed debe dejar otra clase futura con cupo libre")
    mensual = one(db, "SELECT id_plan FROM planes WHERE nombre = 'Mensual'")
    return dict(u=u, hoy=hoy, spin=spin[0], otra=otra, mensual=mensual,
                ana=u["ana"][1], bruno=u["bruno"][1], carla=u["carla"][1])


def cli(db, demo, quien):
    return as_role(db, "cliente", id_usuario=demo["u"][quien][0], id_socio=demo["u"][quien][1])


def test_estado_inicial_del_seed(db, demo):
    check(demo["spin"][1:] == (3, 2, 1), "Sección 9", f"Spinning: (cupo, reservas, libres) = {demo['spin'][1:]}, esperado (3, 2, 1)")
    est = dict(rows(db, """SELECT id_socio, string_agg(estado_calculado, ',') FROM vw_membresias_estado
                           WHERE id_socio IN (%s, %s, %s) GROUP BY id_socio""", (demo["ana"], demo["bruno"], demo["carla"])))
    check("vigente" in est.get(demo["ana"], "") or "por_vencer" in est.get(demo["ana"], ""), "Sección 9", f"Ana: {est.get(demo['ana'])}")
    check("por_vencer" in est.get(demo["bruno"], ""), "Sección 9", f"Bruno debe tener membresía por vencer: {est.get(demo['bruno'])}")
    check("vencida" in est.get(demo["carla"], "") and "vigente" not in est.get(demo["carla"], ""), "Sección 9",
          f"Carla debe tener membresía vencida: {est.get(demo['carla'])}")
    ana_en_spin = one(db, "SELECT count(*) FROM reservas WHERE id_socio=%s AND id_clase=%s AND estado<>'cancelada'",
                      (demo["ana"], demo["spin"][0]))
    check(ana_en_spin == 0, "Sección 9", "Ana no debe tener reserva en el Spinning")


def test_historico_conserva_precio_anterior(db, demo):
    """Sección 9 / R01: hay membresías antiguas del Mensual con precio menor al actual."""
    n = one(db, "SELECT count(*) FROM vw_membresias_estado WHERE plan = 'Mensual' AND precio_acordado < precio_actual_plan")
    check(n >= 1, "R01", "el seed debe tener membresías Mensual con precio anterior al actual")


def test_recorrido_pasos_2_a_7(db, demo):
    spin, otra = demo["spin"][0], demo["otra"]
    occ = "SELECT cupo_maximo, reservas_activas, cupos_disponibles, porcentaje_ocupacion FROM vw_ocupacion_clases WHERE id_clase=%s"
    # Paso 2
    with cli(db, demo, "ana"):
        check(db.execute(occ, (spin,)).fetchone()[:3] == (3, 2, 1), "Paso 2", "Ana debe ver cupo 3, reservas 2, libres 1")
        # Paso 3
        one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (demo["ana"], spin))
        r = db.execute(occ, (spin,)).fetchone()
        check((r[2], float(r[3])) == (0, 100.0), "Paso 3/R10", f"tras reservar: libres {r[2]}, % {r[3]}")
    # Paso 4
    with expect_error(db, "23505", "Paso 4/R14", "Ana repite la reserva"):
        with cli(db, demo, "ana"):
            one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (demo["ana"], spin))
    with expect_error(db, "GY001", "Paso 4/R10", "Bruno sobre la clase llena"):
        with cli(db, demo, "bruno"):
            one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (demo["bruno"], spin))
    with expect_error(db, "GY002", "Paso 4/R12", "Carla sin membresía vigente"):
        with cli(db, demo, "carla"):
            one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (demo["carla"], otra))
    # Paso 5
    precio_antes = one(db, "SELECT precio FROM planes WHERE id_plan=%s", (demo["mensual"],))
    urec = demo["u"]["recepcion"][0]
    with as_role(db, "recepcion", id_usuario=urec):
        m_carla = one(db, "CALL sp_vender_membresia(%s::int, %s::int, 'efectivo', NULL, NULL, NULL)", (demo["carla"], demo["mensual"]))
        cuenta = db.execute("""SELECT socio, plan, estado_calculado, total_pagado, saldo_pendiente FROM vw_membresias_estado
                               WHERE id_membresia = %s""", (m_carla,)).fetchone()
    check(cuenta[0].startswith("Carla") and cuenta[1] == "Mensual" and cuenta[2] == "vigente", "Paso 5", f"estado de cuenta {cuenta}")
    check(cuenta[3] == precio_antes and cuenta[4] == 0, "Paso 5/R06", f"total {cuenta[3]} saldo {cuenta[4]}, precio {precio_antes}")
    check(one(db, "SELECT id_usuario_registro FROM pagos WHERE id_membresia=%s", (m_carla,)) == urec, "Paso 5/D19",
          "el pago debe quedar a nombre de recepción")
    with cli(db, demo, "carla"):
        one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (demo["carla"], otra))
    # Paso 6
    with cli(db, demo, "ana"):
        check(one(db, "SELECT count(DISTINCT id_socio) FROM vw_membresias_estado") == 1, "Paso 6/R24", "Ana ve otros socios")
        check(one(db, "SELECT count(*) FROM pagos p JOIN membresias m USING (id_membresia) WHERE m.id_socio <> %s",
                  (demo["ana"],)) == 0, "Paso 6/R24", "Ana ve pagos ajenos")
        check(one(db, "SELECT count(*) FROM pagos p JOIN membresias m USING (id_membresia) WHERE m.id_socio = %s",
                  (demo["bruno"],)) == 0, "Paso 6/R24", "Ana ve pagos de Bruno")
        mi_reserva = one(db, "SELECT id_reserva FROM reservas WHERE id_clase=%s AND estado='confirmada'", (spin,))
    for desc, q, code in [
        ("reservar para Bruno", f"CALL sp_reservar_clase({demo['bruno']}, {otra}, NULL)", "GY008"),
        ("cambiar precio", "UPDATE planes SET precio = 1 WHERE nombre = 'Mensual'", "42501"),
        ("leer usuarios", "SELECT * FROM usuarios", "42501"),
        ("marcar su asistencia", f"UPDATE reservas SET estado = 'asistio' WHERE id_reserva = {mi_reserva}", "42501"),
    ]:
        with expect_error(db, code, "Paso 6/R25/R27", f"Ana: {desc}"):
            with cli(db, demo, "ana"):
                db.execute(q)
    # Paso 7
    with expect_error(db, "42501", "Paso 7/R27", "recepción cambiando precio"):
        with as_role(db, "recepcion", id_usuario=urec):
            db.execute("UPDATE planes SET precio = precio * 1.15 WHERE nombre = 'Mensual'")
    with as_role(db, "admin", id_usuario=demo["u"]["admin"][0]):
        db.execute("UPDATE planes SET precio = precio * 1.15 WHERE nombre = 'Mensual'")
    precio_nuevo = one(db, "SELECT precio FROM planes WHERE id_plan=%s", (demo["mensual"],))
    r = db.execute("SELECT precio_acordado, precio_actual_plan FROM vw_membresias_estado WHERE id_membresia=%s", (m_carla,)).fetchone()
    check(r == (precio_antes, precio_nuevo), "Paso 7/R01", f"Carla: (acordado, actual) = {r}, esperado {(precio_antes, precio_nuevo)}")
    fin_bruno = one(db, "SELECT max(fecha_fin) FROM membresias WHERE id_socio=%s AND estado='activa'", (demo["bruno"],))
    with as_role(db, "recepcion", id_usuario=urec):
        m_b = one(db, "CALL sp_vender_membresia(%s::int, %s::int, 'tarjeta', NULL, NULL, NULL)", (demo["bruno"], demo["mensual"]))
    r = db.execute("SELECT fecha_inicio, precio_acordado FROM membresias WHERE id_membresia=%s", (m_b,)).fetchone()
    check(r == (fin_bruno + timedelta(days=1), precio_nuevo), "Paso 7/R01/R04",
          f"renovación de Bruno {r}; esperado ({fin_bruno + timedelta(days=1)}, {precio_nuevo})")
    # Paso opcional B
    with expect_error(db, "42501", "Paso B", "recepción cancelando clase"):
        with as_role(db, "recepcion", id_usuario=urec):
            db.execute("CALL sp_cancelar_clase(%s::int, 'Instructor incapacitado', NULL)", (spin,))
    with as_role(db, "admin", id_usuario=demo["u"]["admin"][0]):
        n = one(db, "CALL sp_cancelar_clase(%s::int, 'Instructor incapacitado', NULL)", (spin,))
    check(n == 3, "Paso B/R18", f"debía cancelar 3 reservas, canceló {n}")


@pytest.mark.gym_api
def test_paso_1_autenticacion_demo(api_dsn, test_db):
    with psycopg.connect(test_db["dsn"]) as adm:
        n = adm.execute("SELECT count(*) FROM usuarios WHERE login IN ('admin','recepcion','ana','bruno','carla')").fetchone()[0]
    if n < 5:
        pytest.skip(f"seed sin los 5 usuarios demo (hay {n})")
    with psycopg.connect(api_dsn) as c:
        r = c.execute("SELECT rol FROM fn_autenticar('ANA', 'ana12345')").fetchall()
        check(r == [("cliente",)], "Paso 1/R21", f"'ANA' debe autenticar como cliente; obtuvo {r}")
        check(c.execute("SELECT * FROM fn_autenticar('ana', 'mala')").fetchall() == [], "Paso 1/R21", "contraseña mala")
        for login, pwd, rol in DEMO:
            got = c.execute("SELECT rol FROM fn_autenticar(%s, %s)", (login, pwd)).fetchall()
            check(got == [(rol,)], "7.5", f"usuario demo {login}: {got}")
