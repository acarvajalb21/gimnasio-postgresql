"""Resultados exactos de las vistas (6.3) con datos pequeños calculados a mano."""
from datetime import timedelta
from decimal import Decimal

import pytest

from helpers import as_role, check, one, rows

# =============================================================== vw_ocupacion_clases

COLS_OCUPACION = {"id_clase", "actividad", "intensidad", "sede", "ciudad", "instructor", "inicio", "fin",
                  "estado", "cupo_maximo", "reservas_activas", "asistentes", "cupos_disponibles",
                  "porcentaje_ocupacion"}


@pytest.fixture
def ocupacion(db, datos):
    """Clases propias. Esperado (calculado a mano):
    A cupo 4: 2 confirmadas + 1 asistio + 1 cancelada -> activas 3, asistentes 1, libres 1, 75.0
    B cupo 3: sin reservas                             -> 0, 0, 3, 0.0
    C cupo 3: 2 confirmadas                            -> 2, 0, 1, 66.7
    D cupo 7: 1 no_asistio                             -> 1, 0, 6, 14.3
    E cupo 2: 2 confirmadas (llena)                    -> 2, 0, 0, 100.0
    """
    sede = datos.sede(ciudad="Ciudad QA")
    act = datos.actividad(intensidad="alta")
    ins = datos.instructor(nombres="Ivan", apellidos=datos.u("Quintero"))
    k = dict(id_sede=sede, id_actividad=act)
    A = datos.clase(dia=2, hora="06:00", cupo=4, id_instructor=ins, **k)
    B = datos.clase(dia=2, hora="08:00", cupo=3, id_instructor=ins, **k)
    C = datos.clase(dia=2, hora="10:00", cupo=3, **k)
    D = datos.clase(dia=2, hora="12:00", cupo=7, **k)
    E = datos.clase(dia=2, hora="14:00", cupo=2, **k)
    for _ in range(2):
        datos.reserva(datos.socio_vigente(), A)
        datos.reserva(datos.socio_vigente(), C)
        datos.reserva(datos.socio_vigente(), E)
    datos.reserva_forzada(datos.socio(), A, "asistio")
    datos.reserva_forzada(datos.socio(), A, "cancelada")
    datos.reserva_forzada(datos.socio(), D, "no_asistio")
    esperado = {
        A: (4, 3, 1, 1, Decimal("75.0")),
        B: (3, 0, 0, 3, Decimal("0.0")),
        C: (3, 2, 0, 1, Decimal("66.7")),
        D: (7, 1, 0, 6, Decimal("14.3")),
        E: (2, 2, 0, 0, Decimal("100.0")),
    }
    return dict(sede=sede, act=act, ins=ins, A=A, esperado=esperado)


def _leer_ocupacion(db, ids):
    return {r[0]: tuple(r[1:]) for r in rows(db, """
        SELECT id_clase, cupo_maximo, reservas_activas, asistentes, cupos_disponibles, porcentaje_ocupacion
        FROM vw_ocupacion_clases WHERE id_clase = ANY(%s) ORDER BY id_clase""", (list(ids),))}


def test_ocupacion_columnas(db):
    cols = {d.name for d in db.execute("SELECT * FROM vw_ocupacion_clases LIMIT 0").description}
    check(cols == COLS_OCUPACION, "6.3", f"columnas distintas al modelo: sobran {cols - COLS_OCUPACION}, faltan {COLS_OCUPACION - cols}")


def test_ocupacion_conteos_exactos(db, datos, ocupacion):
    got = _leer_ocupacion(db, ocupacion["esperado"])
    for cid, exp in ocupacion["esperado"].items():
        check(got.get(cid) == exp, "R10/6.3",
              f"clase {cid}: esperado (cupo, activas, asistentes, libres, %)={exp}, obtenido {got.get(cid)}")
        fn = one(db, "SELECT fn_cupos_disponibles(%s)", (cid,))
        check(fn == exp[3], "6.1/6.3", f"clase {cid}: fn_cupos_disponibles={fn} no coincide con la vista ({exp[3]})")


def test_ocupacion_datos_descriptivos(db, datos, ocupacion):
    r = db.execute("""SELECT v.actividad, v.intensidad, v.sede, v.ciudad, v.instructor, v.estado,
                             v.inicio = c.inicio AND v.fin = c.fin
                      FROM vw_ocupacion_clases v JOIN clases c USING (id_clase)
                      WHERE id_clase = %s""", (ocupacion["A"],)).fetchone()
    nombre_act = one(db, "SELECT nombre FROM actividades WHERE id_actividad=%s", (ocupacion["act"],))
    nombre_sede = one(db, "SELECT nombre FROM sedes WHERE id_sede=%s", (ocupacion["sede"],))
    apellido = one(db, "SELECT apellidos FROM instructores WHERE id_instructor=%s", (ocupacion["ins"],))
    check(r[0] == nombre_act and r[1] == "alta", "6.3", f"actividad/intensidad {r[:2]}")
    check(r[2] == nombre_sede and r[3] == "Ciudad QA", "6.3", f"sede/ciudad {r[2:4]}")
    check("Ivan" in r[4] and apellido in r[4], "6.3", f"instructor {r[4]!r} debe incluir nombres y apellidos")
    check(r[5] == "programada" and r[6], "6.3", "estado/horario no coinciden con clases")


def test_ocupacion_clase_cancelada(db, datos):
    c = datos.clase(dia=2, cupo=3)
    r = datos.reserva(datos.socio_vigente(), c)
    with as_role(db, "admin"):
        db.execute("CALL sp_cancelar_clase(%s::int, 'qa', NULL)", (c,))
    got = _leer_ocupacion(db, [c])[c]
    check(got[1] == 0, "R18/6.3", f"clase cancelada con reservas activas {got[1]}")
    check(got[3] == one(db, "SELECT fn_cupos_disponibles(%s)", (c,)) == 0, "6.1/6.3",
          f"clase cancelada: cupos_disponibles {got[3]}, esperado 0 como fn_cupos_disponibles")


@pytest.mark.parametrize("id_socio", ["otro", None])
def test_ocupacion_global_para_cliente(db, datos, ocupacion, id_socio):
    """6.3: security_invoker = off; el cliente (incluso sin app.id_socio) ve los conteos globales."""
    socio = datos.socio() if id_socio else None
    with as_role(db, "cliente", id_socio=socio):
        got = _leer_ocupacion(db, ocupacion["esperado"])
    check(got == ocupacion["esperado"], "6.3/R24", f"el cliente ve ocupación distinta: {got}")


# =============================================================== vw_membresias_estado

COLS_ESTADO = {"id_membresia", "id_socio", "socio", "documento", "plan", "precio_acordado", "precio_actual_plan",
               "fecha_inicio", "fecha_fin", "duracion_dias", "estado_calculado", "dias_restantes",
               "total_pagado", "saldo_pendiente"}


@pytest.fixture
def cuentas(db, datos):
    """Plan de 100.000 y 30 días; luego sube a 150.000. Una membresía por socio (hoy = Bogotá).

    socio  rango                  pagos           estado esperado  total   saldo
    s1     [hoy-10, hoy+19]       60.000+40.000   vigente          100000  0
    s2     [hoy-22, hoy+7]        30.000          por_vencer       30000   70000
    s3     [hoy-21, hoy+8]        (ninguno)       vigente          0       100000
    s4     [hoy-29, hoy]          100.000         por_vencer       100000  0
    s5     [hoy+1, hoy+30]        100.000         futura           100000  0
    s6     [hoy-30, hoy-1]        100.000         vencida          100000  0
    s7     [hoy-5, hoy+24] cancel 100.000         cancelada        100000  0
    """
    p = datos.plan(precio=100000, duracion=30)
    spec = {"s1": (-10, [60000, 40000], "vigente"), "s2": (-22, [30000], "por_vencer"),
            "s3": (-21, [], "vigente"), "s4": (-29, [100000], "por_vencer"),
            "s5": (1, [100000], "futura"), "s6": (-30, [100000], "vencida"),
            "s7": (-5, [100000], "cancelada")}
    out = {}
    for k, (ini, pagos, est) in spec.items():
        s = datos.socio(nombres=f"QA{k}")
        m = datos.membresia(s, p, ini)
        for monto in pagos:
            datos.pago(m, monto)
        if est == "cancelada":
            db.execute("UPDATE membresias SET estado='cancelada' WHERE id_membresia=%s", (m,))
        total = sum(pagos)
        out[k] = dict(socio=s, m=m, estado=est, total=Decimal(total), saldo=Decimal(100000 - total),
                      inicio=datos.dia(ini), fin=datos.dia(ini + 29))
    db.execute("UPDATE planes SET precio = 150000 WHERE id_plan = %s", (p,))
    return out


def _leer_estado(db, ids):
    return {r[0]: r for r in rows(db, """
        SELECT id_membresia, id_socio, socio, documento, plan, precio_acordado, precio_actual_plan,
               fecha_inicio, fecha_fin, duracion_dias, estado_calculado, dias_restantes,
               total_pagado, saldo_pendiente
        FROM vw_membresias_estado WHERE id_membresia = ANY(%s)""", (list(ids),))}


def test_estado_columnas(db):
    cols = {d.name for d in db.execute("SELECT * FROM vw_membresias_estado LIMIT 0").description}
    check(cols == COLS_ESTADO, "6.3", f"columnas distintas al modelo: sobran {cols - COLS_ESTADO}, faltan {COLS_ESTADO - cols}")


def test_estado_de_cuenta_exacto(db, datos, cuentas):
    got = _leer_estado(db, [v["m"] for v in cuentas.values()])
    for k, e in cuentas.items():
        r = got.get(e["m"])
        check(r is not None, "6.3", f"{k}: la membresía no aparece en la vista")
        (_, socio, nombre, _, _, pa, pap, fi, ff, dur, est, dias, total, saldo) = r
        check(socio == e["socio"] and nombre.startswith(f"QA{k}"), "6.3", f"{k}: socio {socio}/{nombre!r}")
        check((fi, ff, dur) == (e["inicio"], e["fin"], 30), "R02/6.3", f"{k}: fechas/duración {(fi, ff, dur)}")
        check((pa, pap) == (100000, 150000), "R01/6.3", f"{k}: precio_acordado/actual {(pa, pap)}")
        check(est == e["estado"], "6.3", f"{k}: estado_calculado {est!r}, esperado {e['estado']!r}")
        check((total, saldo) == (e["total"], e["saldo"]), "D1/6.3",
              f"{k}: total_pagado/saldo {(total, saldo)}, esperado {(e['total'], e['saldo'])}")


def test_estado_dias_restantes_y_umbral_por_vencer(db, datos, cuentas):
    """'por_vencer' = 7 días o menos. Interpretación QA: dias_restantes = fecha_fin - hoy."""
    got = _leer_estado(db, [cuentas[k]["m"] for k in ("s1", "s2", "s3", "s4")])
    for k in ("s1", "s2", "s3", "s4"):
        dias = got[cuentas[k]["m"]][11]
        esperado = (cuentas[k]["fin"] - datos.hoy).days
        check(dias == esperado, "6.3 (interpretación)", f"{k}: dias_restantes {dias}, esperado fecha_fin-hoy = {esperado}")


def test_estado_independiente_de_la_zona_de_sesion(db, datos, cuentas):
    """R20: con otra TimeZone de sesión, s4 (termina hoy en Bogotá) sigue por_vencer y s5 sigue futura."""
    for tz in ("Pacific/Kiritimati", "Etc/GMT+12"):
        db.execute("SELECT set_config('TimeZone', %s, true)", (tz,))
        if one(db, "SELECT CURRENT_DATE <> (now() AT TIME ZONE 'America/Bogota')::date"):
            break
    got = _leer_estado(db, [cuentas["s4"]["m"], cuentas["s5"]["m"], cuentas["s6"]["m"]])
    estados = {k: got[cuentas[k]["m"]][10] for k in ("s4", "s5", "s6")}
    check(estados == {"s4": "por_vencer", "s5": "futura", "s6": "vencida"}, "R20",
          f"con TimeZone={tz} los estados cambian: {estados}")


def test_estado_rls(db, datos, cuentas):
    """R24: el cliente solo ve lo suyo; sin app.id_socio no ve nada (R23); recepción ve todo."""
    ids = [v["m"] for v in cuentas.values()]
    s1 = cuentas["s1"]["socio"]
    with as_role(db, "cliente", id_socio=s1):
        socios = {r[0] for r in rows(db, "SELECT DISTINCT id_socio FROM vw_membresias_estado")}
        check(socios == {s1}, "R24", f"el cliente ve socios {socios}")
    with as_role(db, "cliente", id_socio=None):
        check(one(db, "SELECT count(*) FROM vw_membresias_estado") == 0, "R23", "cliente sin app.id_socio ve filas")
    with as_role(db, "recepcion"):
        n = one(db, "SELECT count(*) FROM vw_membresias_estado WHERE id_membresia = ANY(%s)", (ids,))
        check(n == 7, "7.2", f"recepción debe ver las 7 membresías, ve {n}")
