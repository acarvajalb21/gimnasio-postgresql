"""Matriz rol x operación (7.2, 7.3) y RLS (7.4): lo permitido funciona; lo prohibido
da 42501 / GY008; RLS aísla al cliente (R24); gym_api sin SET ROLE no puede nada (R23)."""
import psycopg
import pytest

from helpers import as_role, check, expect_error, one, rows

ROLES = ["admin", "recepcion", "cliente"]


@pytest.fixture
def base(db, datos):
    """Dos socios con membresía, una clase futura y una reserva de cada uno."""
    a, b = datos.socio_vigente(), datos.socio_vigente()
    c = datos.clase(dia=3, cupo=10)
    ra, rb = datos.reserva(a, c), datos.reserva(b, c)
    ma = one(db, "SELECT id_membresia FROM membresias WHERE id_socio=%s", (a,))
    mb = one(db, "SELECT id_membresia FROM membresias WHERE id_socio=%s", (b,))
    datos.pago(ma, 1000)
    datos.pago(mb, 2000)
    ua, _ = datos.usuario("cliente", a)
    uadm, _ = datos.usuario("admin")
    urec, _ = datos.usuario("recepcion")
    return dict(a=a, b=b, c=c, ra=ra, rb=rb, ma=ma, mb=mb, plan=datos.plan(), sede=datos.sede(),
                act=datos.actividad(), ins=datos.instructor(), clase_libre=datos.clase(dia=9),
                usuarios=dict(cliente=ua, admin=uadm, recepcion=urec))


def _ctx(rol, base):
    """Sesión como la abriría la API: app.id_usuario siempre; app.id_socio solo para cliente."""
    ctx = dict(id_usuario=base["usuarios"][rol])
    if rol == "cliente":
        ctx["id_socio"] = base["a"]
    return ctx


# (descripción, sql, {rol: permitido?}, regla)
MATRIZ = [
    ("ver sedes", "SELECT count(*) FROM sedes", dict(admin=1, recepcion=1, cliente=1), "7.2"),
    ("ver planes", "SELECT count(*) FROM planes", dict(admin=1, recepcion=1, cliente=1), "7.2"),
    ("ver actividades", "SELECT count(*) FROM actividades", dict(admin=1, recepcion=1, cliente=1), "7.2"),
    ("ver clases", "SELECT count(*) FROM clases", dict(admin=1, recepcion=1, cliente=1), "7.2"),
    ("ver ocupación", "SELECT count(*) FROM vw_ocupacion_clases", dict(admin=1, recepcion=1, cliente=1), "7.2"),
    ("ver instructores", "SELECT count(*) FROM instructores", dict(admin=1, recepcion=1, cliente=0), "7.3"),
    ("ver usuarios", "SELECT id_usuario, login, rol, id_socio, activo FROM usuarios", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("leer password_hash", "SELECT password_hash FROM usuarios", dict(admin=0, recepcion=0, cliente=0), "6.2/7.3"),
    ("crear sede", "INSERT INTO sedes (nombre, direccion, ciudad) VALUES ('QA perm '||gen_random_uuid(), 'x', 'y')",
     dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("editar actividad", "UPDATE actividades SET descripcion = 'x' WHERE id_actividad = {act}", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("borrar actividad sin historia", "DELETE FROM actividades WHERE id_actividad = {act}", dict(admin=1, recepcion=0, cliente=0), "4.11"),
    ("editar instructor", "UPDATE instructores SET especialidad = 'x' WHERE id_instructor = {ins}", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("cambiar precio", "UPDATE planes SET precio = precio * 1.15 WHERE id_plan = {plan}", dict(admin=1, recepcion=0, cliente=0), "R27"),
    ("crear plan", "INSERT INTO planes (nombre, precio, duracion_dias) VALUES ('QA perm '||gen_random_uuid(), 1, 1)",
     dict(admin=1, recepcion=0, cliente=0), "R27"),
    ("ajustar cupo", "UPDATE clases SET cupo_maximo = 20 WHERE id_clase = {c}", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("programar clase", "INSERT INTO clases (id_actividad, id_sede, id_instructor, inicio, fin, cupo_maximo) "
     "VALUES ({act}, {sede}, {ins}, now() + interval '40 days', now() + interval '40 days 1 hour', 5)",
     dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("registrar socio", "INSERT INTO socios (documento, nombres, apellidos, email) "
     "VALUES (left(md5(random()::text), 15), 'N', 'A', md5(random()::text) || '@qa.test')",
     dict(admin=1, recepcion=1, cliente=0), "7.2"),
    ("editar socio", "UPDATE socios SET telefono = '123' WHERE id_socio = {b}", dict(admin=1, recepcion=1, cliente=0), "7.2"),
    ("editar su propio socio", "UPDATE socios SET telefono = '123' WHERE id_socio = {a}", dict(cliente=0), "D20"),
    ("insertar membresía directa", "INSERT INTO membresias (id_socio, id_plan, fecha_inicio) VALUES ({a}, {plan}, CURRENT_DATE + 400)",
     dict(admin=0, recepcion=0, cliente=0), "R26"),
    ("insertar pago directo", "INSERT INTO pagos (id_membresia, monto, metodo) VALUES ({ma}, 1, 'efectivo')",
     dict(admin=0, recepcion=0, cliente=0), "R26"),
    ("editar pago", "UPDATE pagos SET monto = 1 WHERE id_membresia = {ma}", dict(admin=0, recepcion=0, cliente=0), "R26"),
    ("borrar pago", "DELETE FROM pagos WHERE id_membresia = {ma}", dict(admin=0, recepcion=0, cliente=0), "R26"),
    ("editar precio_acordado", "UPDATE membresias SET precio_acordado = 1 WHERE id_membresia = {ma}",
     dict(admin=0, recepcion=0, cliente=0), "R26/7.3"),
    ("vender membresía", "CALL sp_vender_membresia({b}, {plan}, 'efectivo', NULL, CURRENT_DATE + 500, NULL)",
     dict(admin=1, recepcion=1, cliente=0), "R26"),
    ("cancelar membresía", "CALL sp_cancelar_membresia({mb}, NULL)", dict(admin=1, recepcion=0, cliente=0), "D17"),
    ("cancelar clase", "CALL sp_cancelar_clase({c}, 'qa', NULL)", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("crear usuario", "CALL sp_crear_usuario('qa_' || left(md5(random()::text), 10), 'clave1234', 'admin', NULL, NULL)",
     dict(admin=1, recepcion=0, cliente=0), "D18"),
    ("desactivar usuario", "UPDATE usuarios SET activo = false WHERE id_usuario = -1", dict(admin=1, recepcion=0, cliente=0), "7.2"),
    ("cambiar login", "UPDATE usuarios SET login = 'x' WHERE id_usuario = -1", dict(admin=0), "7.3"),
    ("fn_autenticar", "SELECT * FROM fn_autenticar('x', 'y')", dict(admin=0, recepcion=0, cliente=0), "7.3"),
    ("cambiar id_clase de una reserva", "UPDATE reservas SET id_clase = id_clase WHERE id_reserva = {ra}",
     dict(admin=0, recepcion=0, cliente=0), "7.3 U(estado)"),
]


CASOS = [(rol, desc, sentencia, permisos[rol], regla)
         for desc, sentencia, permisos, regla in MATRIZ for rol in ROLES if rol in permisos]


@pytest.mark.parametrize("rol,desc,sentencia,permitido,regla", CASOS, ids=[f"{c[0]}-{c[1]}" for c in CASOS])
def test_matriz(db, base, rol, desc, sentencia, permitido, regla):
    q = sentencia.format(**base)
    if permitido:
        with as_role(db, rol, **_ctx(rol, base)):
            try:
                with db.transaction():
                    db.execute(q)
            except psycopg.Error as e:
                pytest.fail(f"[{regla}] {rol} debería poder '{desc}' y falló {e.sqlstate}: {e.diag.message_primary}",
                            pytrace=False)
    else:
        with expect_error(db, "42501", regla, f"{rol} no debe poder '{desc}'"):
            with as_role(db, rol, **_ctx(rol, base)):
                db.execute(q)


# ---------------------------------------------------------------- RLS del cliente (R24, R25)


@pytest.mark.parametrize("tabla,col", [("socios", "id_socio"), ("membresias", "id_socio"), ("reservas", "id_socio")])
def test_rls_cliente_ve_solo_lo_suyo(db, base, tabla, col):
    with as_role(db, "cliente", id_socio=base["a"]):
        vistos = {r[0] for r in rows(db, f"SELECT {col} FROM {tabla}")}
        ajenos = one(db, f"SELECT count(*) FROM {tabla} WHERE {col} = %s", (base["b"],))
    check(vistos == {base["a"]}, "R24", f"{tabla}: el cliente ve id_socio {vistos}")
    check(ajenos == 0, "R24", f"{tabla}: consultar otro socio debe dar 0 filas, no error")


def test_rls_pagos_del_cliente(db, base):
    with as_role(db, "cliente", id_socio=base["a"]):
        pagos = rows(db, "SELECT id_membresia, monto FROM pagos")
        ajenos = one(db, "SELECT count(*) FROM pagos p JOIN membresias m USING (id_membresia) WHERE m.id_socio = %s", (base["b"],))
    check(pagos == [(base["ma"], 1000)], "R24", f"el cliente ve pagos {pagos}")
    check(ajenos == 0, "R24", "el cliente ve pagos de otro socio")


@pytest.mark.parametrize("tabla", ["socios", "membresias", "pagos", "reservas", "vw_membresias_estado"])
def test_rls_cliente_sin_id_socio_no_ve_nada(db, base, tabla):
    """R23: fail-closed."""
    with as_role(db, "cliente", id_socio=None):
        n = one(db, f"SELECT count(*) FROM {tabla}")
    check(n == 0, "R23", f"cliente sin app.id_socio ve {n} filas de {tabla}")


def test_fn_membresia_vigente_de_otro_socio_es_null_para_cliente(db, base):
    """6.1: fn_membresia_vigente es INVOKER; RLS oculta la membresía ajena."""
    with as_role(db, "cliente", id_socio=base["a"]):
        propia = one(db, "SELECT fn_membresia_vigente(%s)", (base["a"],))
        ajena = one(db, "SELECT fn_membresia_vigente(%s)", (base["b"],))
    check(propia == base["ma"], "R07", "el cliente debe ver su propia vigencia")
    check(ajena is None, "R24/6.1", f"el cliente ve la vigencia de otro socio ({ajena})")


def test_cliente_insert_directo(db, base, datos):
    """R25: INSERT directo propio prospera (y pasa por el trigger); ajeno da 42501."""
    with as_role(db, "cliente", id_socio=base["a"]):
        db.execute("INSERT INTO reservas (id_socio, id_clase) VALUES (%s, %s)", (base["a"], base["clase_libre"]))
    with expect_error(db, "42501", "R25", "INSERT de reserva para otro socio"):
        with as_role(db, "cliente", id_socio=base["a"]):
            db.execute("INSERT INTO reservas (id_socio, id_clase) VALUES (%s, %s)", (base["b"], base["clase_libre"]))


def test_cliente_cancela_la_suya_pero_no_marca_asistencia(db, base, datos):
    """R25 / 7.4: WITH CHECK del cliente solo admite 'cancelada'."""
    ini = datos.clase_iniciada()
    r_ini = datos.reserva_forzada(base["a"], ini, "confirmada")
    with expect_error(db, "42501", "R25", "cliente marcando su asistencia"):
        with as_role(db, "cliente", id_socio=base["a"]):
            db.execute("UPDATE reservas SET estado = 'asistio' WHERE id_reserva = %s", (r_ini,))
    with as_role(db, "cliente", id_socio=base["a"]):
        n = db.execute("UPDATE reservas SET estado = 'cancelada' WHERE id_reserva = %s", (base["ra"],)).rowcount
    check(n == 1 and datos.estado_reserva(base["ra"])[0] == "cancelada", "R17/R25", "el cliente no pudo cancelar su reserva")


def test_cliente_no_toca_reserva_ajena(db, base, datos):
    """R25: UPDATE sobre reserva ajena. El modelo dice 42501; en PostgreSQL la política USING
    hace que la fila sea invisible (UPDATE 0). Se acepta cualquiera de los dos, pero la fila
    NO debe cambiar."""
    try:
        with db.transaction():
            with as_role(db, "cliente", id_socio=base["a"]):
                n = db.execute("UPDATE reservas SET estado = 'cancelada' WHERE id_reserva = %s", (base["rb"],)).rowcount
        check(n == 0, "R25", f"el cliente modificó {n} reservas ajenas")
    except psycopg.Error as e:
        check(e.sqlstate == "42501", "R25", f"error inesperado {e.sqlstate}")
    check(datos.estado_reserva(base["rb"])[0] == "confirmada", "R25", "la reserva ajena cambió")


def test_recepcion_marca_asistencia(db, base, datos):
    """D16: admin y recepción marcan asistencia."""
    ini = datos.clase_iniciada()
    r = datos.reserva_forzada(base["a"], ini, "confirmada")
    with as_role(db, "recepcion"):
        db.execute("UPDATE reservas SET estado = 'asistio' WHERE id_reserva = %s", (r,))
    check(datos.estado_reserva(r)[0] == "asistio", "D16", "recepción no pudo marcar asistencia")


def test_recepcion_reserva_para_cualquiera(db, base):
    with as_role(db, "recepcion"):
        db.execute("CALL sp_reservar_clase(%s::int, %s::int, NULL)", (base["b"], base["clase_libre"]))


# ---------------------------------------------------------------- gym_api sin SET ROLE (R23)


@pytest.fixture
def api_conn(api_dsn):
    c = psycopg.connect(api_dsn, autocommit=False)
    yield c
    c.rollback()
    c.close()


@pytest.mark.gym_api
@pytest.mark.parametrize("sentencia", [
    "SELECT * FROM sedes", "SELECT * FROM planes", "SELECT * FROM socios", "SELECT * FROM usuarios",
    "SELECT * FROM membresias", "SELECT * FROM pagos", "SELECT * FROM instructores",
    "SELECT * FROM actividades", "SELECT * FROM clases", "SELECT * FROM reservas",
    "SELECT * FROM vw_ocupacion_clases", "SELECT * FROM vw_membresias_estado",
    "SELECT fn_cupos_disponibles(1)", "SELECT fn_membresia_vigente(1)",
    "CALL sp_reservar_clase(1, 1, NULL)", "CALL sp_vender_membresia(1, 1, 'efectivo', NULL, NULL, NULL)",
    "UPDATE planes SET precio = 1",
])
def test_gym_api_sin_set_role_no_puede_nada(api_conn, sentencia):
    with expect_error(api_conn, "42501", "R23", f"gym_api sin SET ROLE: {sentencia}"):
        api_conn.execute(sentencia)


@pytest.mark.gym_api
def test_gym_api_puede_autenticar_y_asumir_roles(api_conn):
    api_conn.execute("SELECT * FROM fn_autenticar('nadie', 'nada')").fetchall()
    for rol in ("gym_admin", "gym_recepcion", "gym_cliente"):
        with api_conn.transaction():
            api_conn.execute(f"SET LOCAL ROLE {rol}")
            check(one(api_conn, "SELECT current_user") == rol, "7.1.1", f"gym_api no pudo asumir {rol}")
            api_conn.execute("SELECT count(*) FROM sedes")
    with expect_error(api_conn, "42501", "7.1", "gym_api asumiendo gym_owner"):
        api_conn.execute("SET LOCAL ROLE gym_owner")
