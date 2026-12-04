"""Integridad declarativa: FK RESTRICT (R19), UNIQUE (D12), CHECK y EXCLUDE (R04, R09, R14).

Todo corre como superusuario dentro de una transacción revertida.
"""
from datetime import timedelta

import pytest

from helpers import check, expect_error, one

# ---------------------------------------------------------------- FK (R19)


def test_fk_inexistente_23503(db, datos):
    p = datos.plan()
    s = datos.socio()
    m = datos.membresia(s, p, 0)
    with expect_error(db, "23503", "FK membresias.id_socio"):
        db.execute("INSERT INTO membresias (id_socio, id_plan, fecha_inicio) VALUES (-1, %s, CURRENT_DATE)", (p,))
    with expect_error(db, "23503", "FK pagos.id_membresia"):
        datos.pago(-1, 1000)
    with expect_error(db, "23503", "FK pagos.id_usuario_registro"):
        datos.pago(m, 1000, id_usuario=-1)
    with expect_error(db, "23503", "FK clases.id_sede"):
        datos.clase(id_sede=-1)
    with expect_error(db, "23503", "FK usuarios.id_socio"):
        db.execute("INSERT INTO usuarios (login, password_hash, rol, id_socio) VALUES ('qa_fk_x', '$2a$10$x', 'cliente', -1)")


@pytest.mark.parametrize("caso", ["socio", "plan", "membresia", "clase", "sede", "instructor", "actividad"])
def test_borrar_con_historia_falla_23503(db, datos, caso):
    """R19: no se eliminan filas con historia (ON DELETE RESTRICT)."""
    sede, act, ins = datos.sede(), datos.actividad(), datos.instructor()
    p = datos.plan()
    s = datos.socio()
    m = datos.membresia(s, p, -5)
    datos.pago(m, 100000)
    c = datos.clase(dia=3, id_sede=sede, id_actividad=act, id_instructor=ins)
    datos.reserva(s, c)
    objetivo = {"socio": ("socios", "id_socio", s), "plan": ("planes", "id_plan", p),
                "membresia": ("membresias", "id_membresia", m), "clase": ("clases", "id_clase", c),
                "sede": ("sedes", "id_sede", sede), "instructor": ("instructores", "id_instructor", ins),
                "actividad": ("actividades", "id_actividad", act)}[caso]
    with expect_error(db, "23503", "R19", f"DELETE de {caso} con historia"):
        db.execute(f"DELETE FROM {objetivo[0]} WHERE {objetivo[1]} = %s", (objetivo[2],))


def test_borrar_sin_historia_prospera(db, datos):
    """4.11: el DELETE físico prospera sobre filas sin referencias."""
    s = datos.socio()
    sede = datos.sede()
    db.execute("DELETE FROM socios WHERE id_socio = %s", (s,))
    db.execute("DELETE FROM sedes WHERE id_sede = %s", (sede,))
    check(one(db, "SELECT count(*) FROM socios WHERE id_socio = %s", (s,)) == 0, "4.11", "el socio sin historia no se borró")


# ---------------------------------------------------------------- UNIQUE


def test_unicidad_nombres_catalogo(db, datos):
    nombre = datos.u("QA Unico ")
    datos.sede(nombre=nombre)
    with expect_error(db, "23505", "UNIQUE sedes.nombre"):
        datos.sede(nombre=nombre)
    datos.plan(nombre=nombre)
    with expect_error(db, "23505", "UNIQUE planes.nombre"):
        datos.plan(nombre=nombre)
    datos.actividad(nombre=nombre)
    with expect_error(db, "23505", "UNIQUE actividades.nombre"):
        datos.actividad(nombre=nombre)


def test_unicidad_documento_socio(db, datos):
    doc = datos.u("D")
    datos.socio(documento=doc)
    with expect_error(db, "23505", "UNIQUE socios.documento"):
        datos.socio(documento=doc)


def test_email_socio_unico_sin_mayusculas(db, datos):
    """D12: UNIQUE sobre lower(email)."""
    base = datos.u("ana.qa")
    datos.socio(email=f"{base}@qa.test")
    with expect_error(db, "23505", "D12", "mismo email con otras mayúsculas"):
        datos.socio(email=f"{base.upper()}@QA.TEST")
    datos.socio(email=f"{base}x@qa.test")  # distinto: prospera


def test_email_instructor_unico_sin_mayusculas(db, datos):
    base = datos.u("ins.qa")
    datos.instructor(email=f"{base}@qa.test")
    with expect_error(db, "23505", "D12 (instructores)"):
        datos.instructor(email=f"{base.upper()}@Qa.Test")


def test_referencia_pago_unica_si_no_nula(db, datos):
    s = datos.socio()
    m = datos.membresia(s, datos.plan(), 0)
    ref = datos.u("TX")
    datos.pago(m, 10, "transferencia", ref)
    with expect_error(db, "23505", "4.6 referencia única"):
        datos.pago(m, 10, "tarjeta", ref)
    datos.pago(m, 10, "efectivo", None)
    datos.pago(m, 10, "efectivo", None)  # varias NULL permitidas
    check(one(db, "SELECT count(*) FROM pagos WHERE id_membresia = %s", (m,)) == 3, "4.6",
          "dos referencias NULL deben poder coexistir")


def test_una_reserva_activa_por_socio_y_clase(db, datos):
    """R14: 23505 en la segunda reserva activa; tras cancelar, se crea fila nueva."""
    s = datos.socio_vigente()
    c = datos.clase(dia=2)
    r1 = datos.reserva(s, c)
    with expect_error(db, "23505", "R14"):
        datos.reserva(s, c)
    db.execute("UPDATE reservas SET estado = 'cancelada' WHERE id_reserva = %s", (r1,))
    r2 = datos.reserva(s, c)
    check(r2 != r1, "R14", "la nueva reserva debe ser otra fila")
    filas = db.execute("SELECT estado FROM reservas WHERE id_socio = %s AND id_clase = %s ORDER BY id_reserva",
                       (s, c)).fetchall()
    check([f[0] for f in filas] == ["cancelada", "confirmada"], "R14", f"historia esperada [cancelada, confirmada], hay {filas}")


# ---------------------------------------------------------------- CHECK (23514)


@pytest.mark.parametrize("precio,ok", [(0, False), (-1, False), ("0.01", True)])
def test_check_precio_plan(db, datos, precio, ok):
    if ok:
        datos.plan(precio=precio)
    else:
        with expect_error(db, "23514", "4.2 CHECK precio > 0", f"precio={precio}"):
            datos.plan(precio=precio)


@pytest.mark.parametrize("dur,ok", [(0, False), (1, True), (730, True), (731, False)])
def test_check_duracion_plan(db, datos, dur, ok):
    if ok:
        datos.plan(duracion=dur)
    else:
        with expect_error(db, "23514", "4.2 CHECK duracion_dias BETWEEN 1 AND 730", f"dur={dur}"):
            datos.plan(duracion=dur)


@pytest.mark.parametrize("fecha,ok", [("1900-01-01", False), ("1900-01-02", True)])
def test_check_fecha_nacimiento(db, datos, fecha, ok):
    s = datos.socio()
    stmt = "UPDATE socios SET fecha_nacimiento = %s WHERE id_socio = %s"
    if ok:
        db.execute(stmt, (fecha, s))
    else:
        with expect_error(db, "23514", "4.3 CHECK fecha_nacimiento > 1900-01-01"):
            db.execute(stmt, (fecha, s))


def test_check_intensidad(db, datos):
    with expect_error(db, "23514", "4.8 CHECK intensidad"):
        datos.actividad(intensidad="muy")


@pytest.mark.parametrize("minutos,ok", [(0, False), (-5, False), (240, True), (241, False)])
def test_check_duracion_clase(db, datos, minutos, ok):
    """4.9: fin > inicio y fin - inicio <= 4 horas."""
    if ok:
        datos.clase(dia=5, minutos=minutos)
    else:
        with expect_error(db, "23514", "4.9 CHECK fin", f"{minutos} min"):
            datos.clase(dia=5, minutos=minutos)


@pytest.mark.parametrize("cupo,ok", [(0, False), (1, True), (200, True), (201, False)])
def test_check_cupo_clase(db, datos, cupo, ok):
    if ok:
        datos.clase(dia=5, cupo=cupo)
    else:
        with expect_error(db, "23514", "4.9 CHECK cupo_maximo BETWEEN 1 AND 200", f"cupo={cupo}"):
            datos.clase(dia=5, cupo=cupo)


def test_check_estado_y_motivo_clase(db, datos):
    c = datos.clase(dia=5)
    with expect_error(db, "23514", "4.9 CHECK estado"):
        db.execute("UPDATE clases SET estado = 'finalizada' WHERE id_clase = %s", (c,))
    with expect_error(db, "23514", "4.9 motivo obligatorio si cancelada"):
        db.execute("UPDATE clases SET estado = 'cancelada' WHERE id_clase = %s", (c,))
    with expect_error(db, "23514", "4.9 motivo prohibido si programada"):
        db.execute("UPDATE clases SET motivo_cancelacion = 'x' WHERE id_clase = %s", (c,))


def test_check_pagos(db, datos):
    m = datos.membresia(datos.socio(), datos.plan(), 0)
    with expect_error(db, "23514", "4.6 CHECK monto > 0"):
        datos.pago(m, 0)
    with expect_error(db, "23514", "4.6 CHECK metodo", "metodo 'cheque'"):
        datos.pago(m, 10, "cheque")


def test_check_estado_membresia(db, datos):
    m = datos.membresia(datos.socio(), datos.plan(), 0)
    with expect_error(db, ("23514", "GY007"), "4.5 CHECK estado", "estado 'vencida' no existe"):
        db.execute("UPDATE membresias SET estado = 'vencida' WHERE id_membresia = %s", (m,))


def test_check_reservas_sin_trigger(db, datos):
    """4.10: CHECK de estado y coherencia de fecha_cancelacion, aun saltando el trigger."""
    s = datos.socio()
    c = datos.clase(dia=3)
    db.execute("SET LOCAL session_replication_role = replica")
    with expect_error(db, "23514", "4.10 CHECK estado reserva"):
        db.execute("INSERT INTO reservas (id_socio, id_clase, estado) VALUES (%s, %s, 'pendiente')", (s, c))
    with expect_error(db, "23514", "4.10 cancelada exige fecha_cancelacion"):
        db.execute("INSERT INTO reservas (id_socio, id_clase, estado) VALUES (%s, %s, 'cancelada')", (s, c))
    with expect_error(db, "23514", "4.10 fecha_cancelacion solo si cancelada"):
        db.execute("INSERT INTO reservas (id_socio, id_clase, estado, fecha_cancelacion) VALUES (%s, %s, 'confirmada', now())", (s, c))
    db.execute("SET LOCAL session_replication_role = origin")


@pytest.mark.parametrize("login,motivo", [("ab", "muy corto"), ("con espacio", "espacio"),
                                          ("x" * 41, "41 caracteres"), ("ñandú", "caracter no permitido")])
def test_check_login_usuarios(db, login, motivo):
    with expect_error(db, ("23514", "22001"), "4.4 CHECK login", motivo):
        db.execute("INSERT INTO usuarios (login, password_hash, rol) VALUES (%s, '$2a$10$abc', 'admin')", (login,))


def test_check_usuarios_hash_y_coherencia(db, datos):
    with expect_error(db, "23514", "4.4 password_hash bcrypt", "contraseña en claro"):
        db.execute("INSERT INTO usuarios (login, password_hash, rol) VALUES (%s, 'enclaro', 'admin')", (datos.u("qa_"),))
    with expect_error(db, "23514", "R22", "rol cliente sin socio"):
        db.execute("INSERT INTO usuarios (login, password_hash, rol) VALUES (%s, '$2a$10$x', 'cliente')", (datos.u("qa_"),))
    s = datos.socio()
    with expect_error(db, "23514", "R22", "rol admin con socio"):
        db.execute("INSERT INTO usuarios (login, password_hash, rol, id_socio) VALUES (%s, '$2a$10$x', 'admin', %s)", (datos.u("qa_"), s))
    with expect_error(db, "23514", "4.4 CHECK rol"):
        db.execute("INSERT INTO usuarios (login, password_hash, rol) VALUES (%s, '$2a$10$x', 'root')", (datos.u("qa_"),))


# ---------------------------------------------------------------- EXCLUDE


def test_membresias_sin_solapamiento(db, datos):
    """R04: rangos [inicio, fin] inclusivos; las canceladas no cuentan."""
    p = datos.plan(duracion=30)
    s = datos.socio()
    m1 = datos.membresia(s, p, 0)              # [hoy, hoy+29]
    with expect_error(db, "23P01", "R04", "empieza el último día de la anterior (rango inclusivo)"):
        datos.membresia(s, p, 29)
    with expect_error(db, "23P01", "R04", "rango interior"):
        datos.membresia(s, p, 10)
    with expect_error(db, "23P01", "R04", "empieza antes y termina dentro"):
        datos.membresia(s, p, -5)
    datos.membresia(s, p, 30)                  # contigua: prospera
    datos.membresia(datos.socio(), p, 0)       # otro socio, mismo rango: prospera
    db.execute("UPDATE membresias SET estado = 'cancelada' WHERE id_membresia = %s", (m1,))
    datos.membresia(s, p, 0)                   # sobre una cancelada: prospera


def test_instructor_sin_choques(db, datos):
    """R09: [inicio, fin) por instructor, solo clases programadas."""
    i = datos.instructor()
    c1 = datos.clase(dia=4, hora="07:00", minutos=60, id_instructor=i)
    datos.clase(dia=4, hora="08:00", minutos=60, id_instructor=i)       # 8:00 contigua: prospera
    with expect_error(db, "23P01", "R09", "7:30-8:30 cruza"):
        datos.clase(dia=4, hora="07:30", minutos=60, id_instructor=i)
    with expect_error(db, "23P01", "R09", "6:00-7:01 cruza un minuto"):
        datos.clase(dia=4, hora="06:00", minutos=61, id_instructor=i)
    datos.clase(dia=4, hora="07:30", minutos=60)                        # otro instructor: prospera
    db.execute("UPDATE clases SET estado = 'cancelada', motivo_cancelacion = 'qa' WHERE id_clase = %s", (c1,))
    datos.clase(dia=4, hora="06:30", minutos=60, id_instructor=i)       # el hueco de una cancelada: prospera


def test_identidad_generated_always(db, datos):
    """Sección 3: claves INTEGER GENERATED ALWAYS AS IDENTITY."""
    with expect_error(db, "428C9", "Sección 3", "insertar id_sede explícito"):
        db.execute("INSERT INTO sedes (id_sede, nombre, direccion, ciudad) VALUES (999999, %s, 'x', 'y')", (datos.u("S"),))
