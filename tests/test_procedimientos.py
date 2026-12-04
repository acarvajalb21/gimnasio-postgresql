"""Procedimientos (6.2) con entradas válidas, inválidas y de frontera, y operaciones
de varios pasos que fallan a mitad (R06, R08, R18) dejando la base íntegra."""
from datetime import timedelta

import pytest

from helpers import as_role, check, expect_error, one, rows

# =============================================================== sp_vender_membresia


def vender(db, socio, plan, metodo="efectivo", ref=None, inicio=None):
    return one(db, "CALL sp_vender_membresia(%s::int, %s::int, %s::varchar, %s::varchar, %s::date, NULL)",
               (socio, plan, metodo, ref, inicio))


def conteos(db, socio):
    return (one(db, "SELECT count(*) FROM membresias WHERE id_socio = %s", (socio,)),
            one(db, "SELECT count(*) FROM pagos"))


@pytest.fixture
def recepcion(datos):
    uid, _ = datos.usuario("recepcion")
    return uid


def test_vender_valida_crea_membresia_y_pago(db, datos, recepcion):
    """R01, R02, R06, D19: precio y fin congelados; un pago por precio_acordado; quién cobró."""
    p = datos.plan(precio=120000, duracion=30)
    s = datos.socio()
    with as_role(db, "recepcion", id_usuario=recepcion):
        m = vender(db, s, p, "tarjeta", datos.u("REF"))
    fi, ff, precio, estado = db.execute(
        "SELECT fecha_inicio, fecha_fin, precio_acordado, estado FROM membresias WHERE id_membresia=%s", (m,)).fetchone()
    check(fi == datos.hoy, "6.2", f"sin fecha y sin membresías previas debe empezar hoy (Bogotá); empezó {fi}")
    check(ff == datos.hoy + timedelta(days=29), "R02", f"fecha_fin esperada hoy+29, obtenida {ff}")
    check(precio == 120000 and estado == "activa", "R01", f"precio {precio}, estado {estado}")
    pagos = rows(db, "SELECT monto, metodo, id_usuario_registro FROM pagos WHERE id_membresia = %s", (m,))
    check(pagos == [(120000, "tarjeta", recepcion)], "R06/D19", f"se esperaba 1 pago (120000, tarjeta, {recepcion}); hay {pagos}")


@pytest.mark.parametrize("previa,esperado", [
    ("vigente", 20),      # [hoy-10, hoy+19] -> empieza hoy+20 (R04, ejemplo de Bruno)
    ("futura", 40),       # [hoy+10, hoy+39] -> hoy+40
    ("cancelada", 0),     # las canceladas no cuentan -> hoy
    ("vencida", 0),       # terminó hace días -> hoy (no se venden inicios en el pasado)
])
def test_vender_fecha_inicio_automatica(db, datos, recepcion, previa, esperado):
    p = datos.plan(duracion=30)
    s = datos.socio()
    inicio_previa = {"vigente": -10, "futura": 10, "cancelada": -10, "vencida": -40}[previa]
    m0 = datos.membresia(s, p, inicio_previa)
    if previa == "cancelada":
        db.execute("UPDATE membresias SET estado='cancelada' WHERE id_membresia=%s", (m0,))
    with as_role(db, "recepcion", id_usuario=recepcion):
        m = vender(db, s, p)
    fi = one(db, "SELECT fecha_inicio FROM membresias WHERE id_membresia=%s", (m,))
    check(fi == datos.dia(esperado), "R04/6.2",
          f"previa {previa}: fecha_inicio esperada hoy{esperado:+d} ({datos.dia(esperado)}), obtenida {fi}")


def test_vender_fronteras(db, datos, recepcion):
    s = datos.socio()
    p1 = datos.plan(duracion=1)
    with as_role(db, "recepcion", id_usuario=recepcion):
        m = vender(db, s, p1, inicio=datos.dia(5))
        m2 = vender(db, s, p1, inicio=datos.dia(6))   # contigua a la anterior
    r = rows(db, "SELECT fecha_inicio, fecha_fin FROM membresias WHERE id_membresia IN (%s,%s) ORDER BY 1", (m, m2))
    check(r == [(datos.dia(5), datos.dia(5)), (datos.dia(6), datos.dia(6))], "R02",
          f"plan de 1 día: inicio = fin; obtenido {r}")


@pytest.mark.parametrize("caso,codigo,regla", [
    ("metodo_invalido", "23514", "R06"),
    ("referencia_duplicada", "23505", "R06"),
    ("solapada", "23P01", "R04"),
    ("socio_inexistente", "GY005", "GY005"),
    ("plan_inexistente", "GY005", "GY005"),
    ("socio_inactivo", "GY006", "R05"),
    ("plan_inactivo", "GY006", "R05"),
])
def test_vender_errores_no_dejan_rastro(db, datos, recepcion, caso, codigo, regla):
    """R06: si cualquier paso falla (incluido el pago, que va después de la membresía),
    no queda ni membresía ni pago."""
    p = datos.plan(duracion=30, activo=(caso != "plan_inactivo"))
    s = datos.socio(activo=(caso != "socio_inactivo"))
    ref = None
    inicio = None
    if caso == "referencia_duplicada":
        ref = datos.u("DUP")
        datos.pago(datos.membresia(datos.socio(), datos.plan(), 0), 10, "transferencia", ref)
    if caso == "solapada":
        datos.membresia(s, p, 0)
        inicio = datos.dia(15)
    socio_arg = -1 if caso == "socio_inexistente" else s
    plan_arg = -1 if caso == "plan_inexistente" else p
    metodo = "cheque" if caso == "metodo_invalido" else "transferencia"
    antes = conteos(db, s)
    with as_role(db, "recepcion", id_usuario=recepcion):
        with expect_error(db, codigo, regla, f"sp_vender_membresia {caso}"):
            vender(db, socio_arg, plan_arg, metodo, ref, inicio)
    check(conteos(db, s) == antes, "R06", f"{caso}: cambió el número de membresías/pagos {antes} -> {conteos(db, s)}")


def test_vender_como_cliente_42501(db, datos):
    s = datos.socio()
    with as_role(db, "cliente", id_socio=s):
        with expect_error(db, "42501", "R26", "cliente vendiendo membresía"):
            vender(db, s, datos.plan())


# =============================================================== sp_reservar_clase


def reservar(db, socio, clase):
    return one(db, "CALL sp_reservar_clase(%s::int, %s::int, NULL)", (socio, clase))


def test_reservar_valida_como_cliente(db, datos):
    s = datos.socio_vigente()
    c = datos.clase(dia=2, cupo=2)
    with as_role(db, "cliente", id_socio=s):
        r = reservar(db, s, c)
    fila = db.execute("SELECT id_socio, id_clase, estado, fecha_cancelacion, fecha_reserva IS NOT NULL "
                      "FROM reservas WHERE id_reserva=%s", (r,)).fetchone()
    check(fila == (s, c, "confirmada", None, True), "R17", f"reserva creada {fila}")


def test_reservar_gy008_cliente_para_otro(db, datos):
    s, otro = datos.socio_vigente(), datos.socio_vigente()
    c = datos.clase(dia=2)
    with as_role(db, "cliente", id_socio=s):
        with expect_error(db, "GY008", "R25/GY008", "cliente reservando para otro socio"):
            reservar(db, otro, c)
    with as_role(db, "cliente", id_socio=None):
        with expect_error(db, "GY008", "R25/GY008", "cliente sin app.id_socio"):
            reservar(db, s, c)
    check(datos.ocupadas(c) == 0, "R25", "no debía crearse ninguna reserva")


def test_reservar_gy005(db, datos):
    s = datos.socio_vigente()
    c = datos.clase(dia=2)
    with as_role(db, "recepcion"):
        with expect_error(db, "GY005", "GY005", "socio inexistente"):
            reservar(db, -1, c)
        with expect_error(db, "GY005", "GY005", "clase inexistente"):
            reservar(db, s, -1)


def test_reservar_gy001_sin_cupo(db, datos):
    c = datos.clase(dia=2, cupo=1)
    datos.reserva(datos.socio_vigente(), c)
    s = datos.socio_vigente()
    with as_role(db, "cliente", id_socio=s):
        with expect_error(db, "GY001", "R10/GY001", "clase llena"):
            reservar(db, s, c)
    check(datos.ocupadas(c) == 1, "R10", "el cupo quedó excedido")


@pytest.mark.parametrize("caso", ["sin_membresia", "termina_antes", "empieza_despues", "cancelada"])
def test_reservar_gy002_sin_vigencia(db, datos, caso):
    """R12: vigencia en la fecha de la clase (hoy+10)."""
    s = datos.socio()
    p = datos.plan(duracion=30)
    if caso == "termina_antes":
        datos.membresia(s, p, -20)             # [hoy-20, hoy+9]
    elif caso == "empieza_despues":
        datos.membresia(s, p, 11)
    elif caso == "cancelada":
        m = datos.membresia(s, p, 0)
        db.execute("UPDATE membresias SET estado='cancelada' WHERE id_membresia=%s", (m,))
    c = datos.clase(dia=10)
    with as_role(db, "cliente", id_socio=s):
        with expect_error(db, "GY002", "R12/GY002", caso):
            reservar(db, s, c)


def test_reservar_vigencia_en_fecha_de_clase_con_renovacion(db, datos):
    """R12, ejemplo de Carla: vence el día D; la clase es D+1; con renovación desde D+1 prospera."""
    s = datos.socio()
    p = datos.plan(duracion=30)
    datos.membresia(s, p, -26)                 # [hoy-26, hoy+3]
    c = datos.clase(dia=4)
    with as_role(db, "cliente", id_socio=s):
        with expect_error(db, "GY002", "R12", "clase al día siguiente del vencimiento"):
            reservar(db, s, c)
    datos.membresia(s, p, 4)                   # renovación desde hoy+4
    with as_role(db, "cliente", id_socio=s):
        reservar(db, s, c)


@pytest.mark.parametrize("tz", ["UTC", "Etc/GMT+12", "Pacific/Kiritimati"])
def test_reservar_fecha_local_bogota(db, datos, tz):
    """R12 + R20: la fecha de la clase es (inicio AT TIME ZONE 'America/Bogota')::date,
    sea cual sea la TimeZone de la sesión. Membresía hasta D = hoy+3."""
    s = datos.socio()
    datos.membresia(s, datos.plan(duracion=30), -26)      # fin = hoy+3
    tarde = datos.clase(dia=3, hora="23:00", minutos=50)  # D 23:00 Bogotá (D+1 04:00 UTC)
    madrugada = datos.clase(dia=4, hora="00:30", minutos=50)  # D+1 00:30 Bogotá
    db.execute("SELECT set_config('TimeZone', %s, true)", (tz,))
    with as_role(db, "cliente", id_socio=s):
        reservar(db, s, tarde)
        with expect_error(db, "GY002", "R12/R20", f"TimeZone={tz}: clase D+1 00:30 Bogotá fuera de vigencia"):
            reservar(db, s, madrugada)


def test_reservar_gy003_clase_no_futura_o_cancelada(db, datos):
    """R13."""
    s = datos.socio_vigente()
    pasada = datos.clase(dia=-1)
    ahora = datos.clase(inicio=datos.ahora_mas("0 seconds"))
    cancelada = datos.clase(dia=2)
    db.execute("UPDATE clases SET estado='cancelada', motivo_cancelacion='qa' WHERE id_clase=%s", (cancelada,))
    futura = datos.clase(inicio=datos.ahora_mas("2 minutes"))
    with as_role(db, "cliente", id_socio=s):
        for c, d in [(pasada, "clase de ayer"), (ahora, "clase que inicia en now()"), (cancelada, "clase cancelada")]:
            with expect_error(db, "GY003", "R13/GY003", d):
                reservar(db, s, c)
        reservar(db, s, futura)  # frontera: dentro de 2 minutos sí


def test_reservar_gy004_cruce_de_horario(db, datos):
    """R15: aunque sean de sedes distintas; contiguas o canceladas no cuentan."""
    s = datos.socio_vigente()
    a = datos.clase(dia=6, hora="07:00", id_sede=datos.sede())
    cruza = datos.clase(dia=6, hora="07:30", id_sede=datos.sede())
    contigua = datos.clase(dia=6, hora="08:00", id_sede=datos.sede())
    previa = datos.clase(dia=6, hora="05:30", minutos=60)
    tambien_cruza = datos.clase(dia=6, hora="06:00", minutos=30)
    with as_role(db, "cliente", id_socio=s):
        ra = reservar(db, s, a)
        with expect_error(db, "GY004", "R15/GY004", "7:30 cruza con 7:00-8:00 en otra sede"):
            reservar(db, s, cruza)
        rc = reservar(db, s, contigua)  # 8:00-9:00 contigua a 7:00-8:00: prospera
        db.execute("UPDATE reservas SET estado='cancelada' WHERE id_reserva=%s", (ra,))
        with expect_error(db, "GY004", "R15/GY004", "7:30-8:30 aún cruza con 8:00-9:00"):
            reservar(db, s, cruza)
        db.execute("UPDATE reservas SET estado='cancelada' WHERE id_reserva=%s", (rc,))
        reservar(db, s, cruza)  # las reservas cruzadas fueron canceladas: ya no bloquean
    with as_role(db, "cliente", id_socio=s):
        reservar(db, s, previa)
        with expect_error(db, "GY004", "R15/GY004", "6:00-6:30 dentro de 5:30-6:30"):
            reservar(db, s, tambien_cruza)


def test_reservar_gy006_socio_inactivo(db, datos):
    s = datos.socio_vigente(activo=False)
    c = datos.clase(dia=2)
    with as_role(db, "recepcion"):
        with expect_error(db, "GY006", "R16/GY006"):
            reservar(db, s, c)


def test_reservar_duplicada_23505(db, datos):
    s = datos.socio_vigente()
    c = datos.clase(dia=2)
    with as_role(db, "cliente", id_socio=s):
        reservar(db, s, c)
        with expect_error(db, "23505", "R14"):
            reservar(db, s, c)


@pytest.mark.parametrize("caso,codigo", [
    ("llena_y_sin_membresia", "GY002"),       # paso 6 antes que paso 8
    ("inactivo_y_sin_membresia", "GY006"),    # paso 4 antes que paso 6
    ("pasada_e_inactivo", "GY003"),           # paso 3 antes que paso 4
    ("duplicada_y_llena", "23505"),           # paso 5 antes que paso 8
])
def test_orden_de_validacion(db, datos, caso, codigo):
    """6.4: orden de validación de trg_reservas_validar en INSERT."""
    if caso == "llena_y_sin_membresia":
        c = datos.clase(dia=2, cupo=1); datos.reserva(datos.socio_vigente(), c); s = datos.socio()
    elif caso == "inactivo_y_sin_membresia":
        c = datos.clase(dia=2); s = datos.socio(activo=False)
    elif caso == "pasada_e_inactivo":
        c = datos.clase(dia=-2); s = datos.socio_vigente(activo=False)
    else:
        c = datos.clase(dia=2, cupo=1); s = datos.socio_vigente(); datos.reserva(s, c)
    with as_role(db, "recepcion"):
        with expect_error(db, codigo, "6.4 orden", caso):
            reservar(db, s, c)


# =============================================================== sp_cancelar_clase


def cancelar_clase(db, clase, motivo):
    return one(db, "CALL sp_cancelar_clase(%s::int, %s::varchar, NULL)", (clase, motivo))


def _clase_con_reservas(datos, db, n_confirmadas=3):
    c = datos.clase(dia=3, cupo=5)
    confirmadas = [datos.reserva(datos.socio_vigente(), c) for _ in range(n_confirmadas)]
    previa = datos.reserva(datos.socio_vigente(), c)
    db.execute("UPDATE reservas SET estado='cancelada' WHERE id_reserva=%s", (previa,))
    db.execute("SET LOCAL session_replication_role = replica")
    db.execute("UPDATE reservas SET fecha_cancelacion = '2020-01-01 12:00+00' WHERE id_reserva=%s", (previa,))
    db.execute("SET LOCAL session_replication_role = origin")
    return c, confirmadas, previa


def test_cancelar_clase_atomica(db, datos):
    """R18: devuelve 3, la clase queda cancelada con motivo, sus reservas confirmadas canceladas
    y la que ya estaba cancelada conserva su fecha."""
    c, confirmadas, previa = _clase_con_reservas(datos, db)
    with as_role(db, "admin"):
        n = cancelar_clase(db, c, "Instructor incapacitado")
    check(n == 3, "R18", f"debía devolver 3, devolvió {n}")
    estado, motivo = db.execute("SELECT estado, motivo_cancelacion FROM clases WHERE id_clase=%s", (c,)).fetchone()
    check((estado, motivo) == ("cancelada", "Instructor incapacitado"), "R18", f"clase quedó {estado}/{motivo}")
    for r in confirmadas:
        e, fc = datos.estado_reserva(r)
        check(e == "cancelada" and fc is not None, "R18", f"reserva {r} quedó {e}, fecha_cancelacion={fc}")
    fc_prev = one(db, "SELECT (fecha_cancelacion AT TIME ZONE 'UTC')::date FROM reservas WHERE id_reserva=%s", (previa,))
    check(str(fc_prev) == "2020-01-01", "R18", "no debe tocar reservas ya canceladas")
    check(datos.ocupadas(c) == 0, "R18", "la clase cancelada no debe ocupar cupos")


def test_cancelar_clase_falla_a_mitad_y_revierte(db, datos):
    """R18 / D8: se inyecta un fallo al cancelar la 3.ª reserva (después de actualizar la clase
    y otras reservas). Nada debe quedar a medias."""
    c, confirmadas, _ = _clase_con_reservas(datos, db)
    victima = confirmadas[-1]
    db.execute("""CREATE FUNCTION qa_falla_inyectada() RETURNS trigger LANGUAGE plpgsql AS
                  $$BEGIN RAISE EXCEPTION 'fallo inyectado por QA' USING ERRCODE = 'QA001'; END$$""")
    db.execute(f"""CREATE TRIGGER zz_qa_falla BEFORE UPDATE ON reservas FOR EACH ROW
                   WHEN (OLD.id_reserva = {int(victima)}) EXECUTE FUNCTION qa_falla_inyectada()""")
    with as_role(db, "admin"):
        with expect_error(db, "QA001", "R18", "fallo inyectado durante sp_cancelar_clase"):
            cancelar_clase(db, c, "Motivo QA")
    estado, motivo = db.execute("SELECT estado, motivo_cancelacion FROM clases WHERE id_clase=%s", (c,)).fetchone()
    check((estado, motivo) == ("programada", None), "R18", f"la clase quedó {estado}/{motivo} tras el fallo")
    estados = [datos.estado_reserva(r)[0] for r in confirmadas]
    check(estados == ["confirmada"] * 3, "R18", f"reservas tras el fallo: {estados}")


def test_cancelar_clase_sin_reservas_y_frontera(db, datos):
    c = datos.clase(inicio=datos.ahora_mas("1 minute"))
    with as_role(db, "admin"):
        check(cancelar_clase(db, c, "x") == 0, "R18", "clase sin reservas debe devolver 0")


@pytest.mark.parametrize("caso,codigo", [
    ("inexistente", "GY005"), ("ya_cancelada", "GY003"), ("iniciada", "GY003"),
    ("motivo_vacio", "23514"), ("motivo_nulo", "23514"),
])
def test_cancelar_clase_errores(db, datos, caso, codigo):
    c = datos.clase_iniciada() if caso == "iniciada" else datos.clase(dia=3)
    r = datos.reserva(datos.socio_vigente(), c) if caso != "iniciada" else None
    if caso == "ya_cancelada":
        with as_role(db, "admin"):
            cancelar_clase(db, c, "primera")
    motivo = {"motivo_vacio": "", "motivo_nulo": None}.get(caso, "Motivo QA")
    with as_role(db, "admin"):
        with expect_error(db, codigo, "R18", caso):
            cancelar_clase(db, -1 if caso == "inexistente" else c, motivo)
    if caso in ("motivo_vacio", "motivo_nulo"):
        check(datos.estado_reserva(r)[0] == "confirmada", "R18", "la reserva cambió pese al error")


def test_cancelar_clase_recepcion_42501(db, datos):
    c = datos.clase(dia=3)
    with as_role(db, "recepcion"):
        with expect_error(db, "42501", "7.2", "recepción cancelando clase"):
            cancelar_clase(db, c, "x")


# =============================================================== sp_cancelar_membresia


def cancelar_membresia(db, m):
    return one(db, "CALL sp_cancelar_membresia(%s::int, NULL)", (m,))


def _escenario_bruno(datos, db):
    """R08: M1 [hoy, hoy+29], M2 [hoy+30, hoy+59]; reservas en hoy+5 y hoy+27 (solo M1)
    y hoy+32 (M2); una ya cancelada en hoy+28; otro socio en la clase de hoy+27."""
    s = datos.socio()
    p = datos.plan(duracion=30)
    m1 = datos.membresia(s, p, 0)
    m2 = datos.membresia(s, p, 30)
    c5, c27, c28, c32 = (datos.clase(dia=d, cupo=5) for d in (5, 27, 28, 32))
    r5, r27, r32 = datos.reserva(s, c5), datos.reserva(s, c27), datos.reserva(s, c32)
    r28 = datos.reserva(s, c28)
    db.execute("UPDATE reservas SET estado='cancelada' WHERE id_reserva=%s", (r28,))
    otro = datos.socio_vigente()
    r_otro = datos.reserva(otro, c27)
    return dict(s=s, m1=m1, m2=m2, r5=r5, r27=r27, r32=r32, r28=r28, r_otro=r_otro)


def test_cancelar_membresia_libera_solo_lo_no_cubierto(db, datos):
    e = _escenario_bruno(datos, db)
    with as_role(db, "admin"):
        n = cancelar_membresia(db, e["m1"])
    check(n == 2, "R08", f"debía cancelar 2 reservas (hoy+5, hoy+27), canceló {n}")
    estado, fc = db.execute("SELECT estado, fecha_cancelacion FROM membresias WHERE id_membresia=%s", (e["m1"],)).fetchone()
    check(estado == "cancelada" and fc is not None, "R03/R08", f"membresía quedó {estado}, fecha_cancelacion={fc}")
    esperado = {"r5": "cancelada", "r27": "cancelada", "r32": "confirmada", "r28": "cancelada", "r_otro": "confirmada"}
    for k, v in esperado.items():
        got = datos.estado_reserva(e[k])[0]
        check(got == v, "R08", f"reserva {k}: esperado {v}, obtenido {got}")


def test_cancelar_membresia_falla_a_mitad_y_revierte(db, datos):
    e = _escenario_bruno(datos, db)
    db.execute("""CREATE FUNCTION qa_falla_inyectada() RETURNS trigger LANGUAGE plpgsql AS
                  $$BEGIN RAISE EXCEPTION 'fallo inyectado por QA' USING ERRCODE = 'QA001'; END$$""")
    db.execute(f"""CREATE TRIGGER zz_qa_falla BEFORE UPDATE ON reservas FOR EACH ROW
                   WHEN (OLD.id_reserva = {int(e['r27'])}) EXECUTE FUNCTION qa_falla_inyectada()""")
    with as_role(db, "admin"):
        with expect_error(db, "QA001", "R08", "fallo inyectado durante sp_cancelar_membresia"):
            cancelar_membresia(db, e["m1"])
    check(one(db, "SELECT estado FROM membresias WHERE id_membresia=%s", (e["m1"],)) == "activa", "R08",
          "la membresía quedó cancelada pese al fallo")
    check(datos.estado_reserva(e["r5"])[0] == "confirmada", "R08", "la reserva de hoy+5 quedó cancelada pese al fallo")


@pytest.mark.parametrize("caso,codigo,rol", [
    ("inexistente", "GY005", "admin"), ("ya_cancelada", "GY003", "admin"), ("recepcion", "42501", "recepcion"),
])
def test_cancelar_membresia_errores(db, datos, caso, codigo, rol):
    m = datos.membresia(datos.socio(), datos.plan(), 0)
    if caso == "ya_cancelada":
        with as_role(db, "admin"):
            cancelar_membresia(db, m)
    with as_role(db, rol):
        with expect_error(db, codigo, "R08/D17", caso):
            cancelar_membresia(db, -1 if caso == "inexistente" else m)


# =============================================================== sp_crear_usuario


def crear_usuario(db, login, pwd, rol, socio=None):
    return one(db, "CALL sp_crear_usuario(%s::varchar, %s::text, %s::varchar, %s::int, NULL)", (login, pwd, rol, socio))


@pytest.mark.parametrize("largo", [8, 72])
def test_crear_usuario_valido_fronteras(db, datos, largo):
    s = datos.socio()
    pwd = "p" * largo
    login = datos.u("qa_")
    with as_role(db, "admin"):
        uid = crear_usuario(db, login, pwd, "cliente", s)
    h, rol, socio, activo = db.execute(
        "SELECT password_hash, rol, id_socio, activo FROM usuarios WHERE id_usuario=%s", (uid,)).fetchone()
    check(h.startswith("$2") and "$10$" in h and pwd not in h, "4.4", f"hash no es bcrypt coste 10: {h[:7]}")
    check((rol, socio, activo) == ("cliente", s, True), "6.2", f"usuario creado {rol}/{socio}/{activo}")
    check(len(rows(db, "SELECT 1 FROM fn_autenticar(%s::varchar, %s::text)", (login, pwd))) == 1, "R21",
          "el usuario recién creado no puede autenticarse")


@pytest.mark.parametrize("caso,codigo", [
    ("clave_7", "23514"), ("clave_73", "23514"), ("clave_nula", ("23514", "23502")),
    ("rol_invalido", "23514"), ("cliente_sin_socio", "23514"), ("admin_con_socio", "23514"),
    ("login_invalido", "23514"), ("login_duplicado_mayusculas", "23505"),
    ("socio_con_usuario", "23505"), ("socio_inexistente", "GY005"),
])
def test_crear_usuario_errores(db, datos, caso, codigo):
    s = datos.socio()
    existente = datos.u("qa_")
    with as_role(db, "admin"):
        crear_usuario(db, existente, "clave1234", "cliente", s)
    s2 = datos.socio()
    args = {
        "clave_7": (datos.u("qa_"), "p" * 7, "cliente", s2),
        "clave_73": (datos.u("qa_"), "p" * 73, "cliente", s2),
        "clave_nula": (datos.u("qa_"), None, "cliente", s2),
        "rol_invalido": (datos.u("qa_"), "clave1234", "root", None),
        "cliente_sin_socio": (datos.u("qa_"), "clave1234", "cliente", None),
        "admin_con_socio": (datos.u("qa_"), "clave1234", "admin", s2),
        "login_invalido": ("a b", "clave1234", "admin", None),
        "login_duplicado_mayusculas": (existente.upper(), "clave1234", "cliente", s2),
        "socio_con_usuario": (datos.u("qa_"), "clave1234", "cliente", s),
        "socio_inexistente": (datos.u("qa_"), "clave1234", "cliente", -1),
    }[caso]
    antes = one(db, "SELECT count(*) FROM usuarios")
    with as_role(db, "admin"):
        with expect_error(db, codigo, "R22", caso):
            crear_usuario(db, *args)
    check(one(db, "SELECT count(*) FROM usuarios") == antes, "R22", f"{caso}: se creó un usuario pese al error")


def test_crear_usuario_recepcion_42501(db, datos):
    with as_role(db, "recepcion"):
        with expect_error(db, "42501", "D18", "recepción creando usuarios"):
            crear_usuario(db, datos.u("qa_"), "clave1234", "admin")
