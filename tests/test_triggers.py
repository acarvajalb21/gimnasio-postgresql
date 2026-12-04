"""Efectos de cada trigger (6.4), probados por INSERT/UPDATE directos (sin procedimientos),
para demostrar que las reglas valen "por cualquier vía de entrada"."""
from datetime import date, timedelta

import pytest

from helpers import check, expect_error, one

# =============================================================== trg_membresias_condiciones


def test_insert_ignora_precio_y_fin_enviados(db, datos):
    """R01, R02: el trigger sobrescribe lo que envíe el cliente. Ejemplo del modelo:
    plan de 30 días desde el 10-ene-2026 -> fecha_fin 08-feb-2026."""
    p = datos.plan(precio=120000, duracion=30)
    s = datos.socio()
    m = one(db, """INSERT INTO membresias (id_socio, id_plan, fecha_inicio, fecha_fin, precio_acordado)
                   VALUES (%s, %s, '2026-01-10', '2030-01-01', 1) RETURNING id_membresia""", (s, p))
    ff, precio = db.execute("SELECT fecha_fin, precio_acordado FROM membresias WHERE id_membresia=%s", (m,)).fetchone()
    check(ff == date(2026, 2, 8), "R02", f"fecha_fin esperada 2026-02-08, obtenida {ff}")
    check(precio == 120000, "R01", f"precio_acordado esperado 120000, obtenido {precio}")


def test_cambio_de_plan_no_altera_membresias(db, datos):
    """R01/R02: Ana compra a 120.000; el plan sube a 135.000 y cambia a 84 días; la suya no cambia;
    una compra posterior toma los valores nuevos."""
    p = datos.plan(precio=120000, duracion=90)
    ana, otro = datos.socio(), datos.socio()
    m_ana = datos.membresia(ana, p, date(2026, 1, 10))
    db.execute("UPDATE planes SET precio = 135000, duracion_dias = 84 WHERE id_plan = %s", (p,))
    r = db.execute("SELECT precio_acordado, fecha_fin FROM membresias WHERE id_membresia=%s", (m_ana,)).fetchone()
    check(r == (120000, date(2026, 4, 9)), "R01/R02", f"membresía de Ana cambió: {r}")
    m2 = datos.membresia(otro, p, date(2026, 2, 2))
    r2 = db.execute("SELECT precio_acordado, fecha_fin FROM membresias WHERE id_membresia=%s", (m2,)).fetchone()
    check(r2 == (135000, date(2026, 4, 26)), "R01/R02", f"compra posterior: esperado (135000, 2026-04-26), obtenido {r2}")


@pytest.mark.parametrize("columna,valor", [
    ("precio_acordado", "1"), ("fecha_fin", "fecha_fin + 1"), ("fecha_inicio", "fecha_inicio - 1"),
    ("id_plan", "id_plan"), ("id_socio", "id_socio"),
])
def test_condiciones_congeladas_gy007(db, datos, columna, valor):
    """R03: no se modifican condiciones de la compra."""
    s = datos.socio()
    m = datos.membresia(s, datos.plan(), 0)
    if columna == "id_plan":
        valor = str(datos.plan())
    elif columna == "id_socio":
        valor = str(datos.socio())
    with expect_error(db, "GY007", "R03/GY007", f"UPDATE de {columna}"):
        db.execute(f"UPDATE membresias SET {columna} = {valor} WHERE id_membresia = %s", (m,))


def test_cancelar_asigna_fecha_y_no_se_reactiva(db, datos):
    """R03: activa -> cancelada asigna fecha_cancelacion; cancelada -> activa da GY007."""
    m = datos.membresia(datos.socio(), datos.plan(), 0)
    db.execute("UPDATE membresias SET estado = 'cancelada' WHERE id_membresia = %s", (m,))
    fc = one(db, "SELECT fecha_cancelacion FROM membresias WHERE id_membresia=%s", (m,))
    check(fc is not None, "R03", "el trigger no asignó fecha_cancelacion")
    with expect_error(db, "GY007", "R03/GY007", "reactivar membresía cancelada"):
        db.execute("UPDATE membresias SET estado = 'activa' WHERE id_membresia = %s", (m,))


def test_insert_plan_inactivo_o_inexistente(db, datos):
    s = datos.socio()
    with expect_error(db, "GY006", "R05/GY006", "INSERT con plan inactivo"):
        datos.membresia(s, datos.plan(activo=False), 0)
    with expect_error(db, "GY005", "GY005", "INSERT con plan inexistente"):
        datos.membresia(s, -1, 0)


# =============================================================== trg_reservas_validar (INSERT)


def test_insert_directo_respeta_cupo(db, datos):
    """R10 por INSERT directo (sin sp_reservar_clase)."""
    c = datos.clase(dia=2, cupo=2)
    datos.reserva(datos.socio_vigente(), c)
    datos.reserva_forzada(datos.socio(), c, "asistio")   # también ocupa cupo
    with expect_error(db, "GY001", "R10/GY001", "INSERT directo sobre clase llena"):
        datos.reserva(datos.socio_vigente(), c)
    check(datos.ocupadas(c) == 2, "R10", "cupo excedido")


@pytest.mark.parametrize("estado", ["asistio", "no_asistio", "cancelada"])
def test_insert_solo_confirmada(db, datos, estado):
    """6.4 paso 2: una reserva nueva solo puede nacer 'confirmada'."""
    s = datos.socio_vigente()
    c = datos.clase(dia=2)
    with expect_error(db, ("GY003", "23514"), "R17/GY003", f"INSERT con estado {estado}"):
        db.execute("INSERT INTO reservas (id_socio, id_clase, estado) VALUES (%s, %s, %s)", (s, c, estado))


def test_insert_asigna_defaults(db, datos):
    r = datos.reserva(datos.socio_vigente(), datos.clase(dia=2))
    e, fc = datos.estado_reserva(r)
    check((e, fc) == ("confirmada", None), "4.10", f"defaults de reserva: {e}, {fc}")


# =============================================================== trg_reservas_validar (UPDATE, R17)


def _reserva(datos, clase_iniciada: bool, estado="confirmada", cancelada=False):
    s = datos.socio_vigente()
    if cancelada:
        c = datos.clase(dia=2)
        datos.conn.execute("UPDATE clases SET estado='cancelada', motivo_cancelacion='qa' WHERE id_clase=%s", (c,))
    else:
        c = datos.clase_iniciada() if clase_iniciada else datos.clase(dia=2)
    return datos.reserva_forzada(s, c, estado)


TRANSICIONES = [
    # (estado_inicial, clase iniciada?, nuevo, permitido, motivo)
    ("confirmada", False, "cancelada", True, "cancelar antes del inicio (D3)"),
    ("confirmada", True, "cancelada", False, "cancelar después del inicio (D3)"),
    ("confirmada", False, "asistio", False, "asistencia antes del inicio"),
    ("confirmada", True, "asistio", True, "asistencia desde el inicio"),
    ("confirmada", True, "no_asistio", True, "inasistencia desde el inicio"),
    ("asistio", True, "no_asistio", True, "corrección"),
    ("no_asistio", True, "asistio", True, "corrección"),
    ("asistio", True, "cancelada", False, "asistio no se cancela"),
    ("asistio", True, "confirmada", False, "no se vuelve a confirmada"),
    ("cancelada", False, "confirmada", False, "cancelada es final"),
    ("cancelada", True, "asistio", False, "cancelada es final"),
    ("cancelada", False, "no_asistio", False, "cancelada es final"),
]


@pytest.mark.parametrize("ini,iniciada,nuevo,ok,motivo", TRANSICIONES)
def test_transiciones_reserva(db, datos, ini, iniciada, nuevo, ok, motivo):
    """R17: tabla de transiciones."""
    r = _reserva(datos, iniciada, ini)
    stmt = "UPDATE reservas SET estado = %s WHERE id_reserva = %s"
    if ok:
        db.execute(stmt, (nuevo, r))
        e, fc = datos.estado_reserva(r)
        check(e == nuevo, "R17", f"{ini}->{nuevo}: quedó {e}")
        check((fc is not None) == (nuevo == "cancelada"), "R17", f"{ini}->{nuevo}: fecha_cancelacion={fc}")
    else:
        with expect_error(db, "GY003", "R17/GY003", f"{ini}->{nuevo} ({motivo})"):
            db.execute(stmt, (nuevo, r))


def test_asistencia_en_clase_cancelada_gy003(db, datos):
    """R17: asistio/no_asistio exige clase no cancelada."""
    r = _reserva(datos, False, "confirmada", cancelada=True)
    with expect_error(db, "GY003", "R17/GY003", "marcar asistencia en clase cancelada"):
        db.execute("UPDATE reservas SET estado='asistio' WHERE id_reserva=%s", (r,))


# =============================================================== trg_clases_validar_cupo


def test_cupo_no_baja_de_lo_ocupado(db, datos):
    """R11: 3 ocupan (confirmada, asistio, no_asistio) + 1 cancelada."""
    c = datos.clase(dia=2, cupo=5)
    datos.reserva(datos.socio_vigente(), c)
    datos.reserva_forzada(datos.socio(), c, "asistio")
    datos.reserva_forzada(datos.socio(), c, "no_asistio")
    datos.reserva_forzada(datos.socio(), c, "cancelada")
    db.execute("UPDATE clases SET cupo_maximo = 3 WHERE id_clase = %s", (c,))   # frontera: igual a lo ocupado
    with expect_error(db, "GY003", "R11/GY003", "bajar cupo a 2 con 3 ocupadas"):
        db.execute("UPDATE clases SET cupo_maximo = 2 WHERE id_clase = %s", (c,))
    db.execute("UPDATE clases SET cupo_maximo = 10 WHERE id_clase = %s", (c,))  # subir siempre se puede
    check(one(db, "SELECT cupo_maximo FROM clases WHERE id_clase=%s", (c,)) == 10, "R11", "no se pudo subir el cupo")


def test_otros_updates_de_clase_no_disparan_validacion_de_cupo(db, datos):
    c = datos.clase(dia=2, cupo=1)
    datos.reserva(datos.socio_vigente(), c)
    db.execute("UPDATE clases SET fin = fin + interval '10 minutes' WHERE id_clase = %s", (c,))


# =============================================================== trg_clases_validar_recursos (4.1, 4.7)


def test_sede_o_instructor_inactivos_no_reciben_clases(db, datos):
    """4.1: una sede inactiva no admite clases nuevas; 4.7: un instructor inactivo no recibe clases nuevas.
    El modelo no fija el SQLSTATE; la implementación usa GY006 (recurso inactivo)."""
    datos.default_actividad(), datos.default_sede()  # fuera del SAVEPOINT que se revierte
    with expect_error(db, "GY006", "4.1", "clase nueva en sede inactiva"):
        datos.clase(dia=3, id_sede=datos.sede(activa=False))
    with expect_error(db, "GY006", "4.7", "clase nueva con instructor inactivo"):
        datos.clase(dia=3, id_instructor=datos.instructor(activo=False))
    c = datos.clase(dia=3)
    with expect_error(db, "GY006", "4.7", "reasignar clase a instructor inactivo"):
        db.execute("UPDATE clases SET id_instructor = %s WHERE id_clase = %s", (datos.instructor(activo=False), c))
