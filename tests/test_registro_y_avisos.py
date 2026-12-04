"""Registro público (R28: sp_registrar_cliente, POST /auth/registro) y avisos en
tiempo real (R29: triggers trg_<tabla>_notificar -> pg_notify('gym_cambios') ->
GET /eventos)."""
from __future__ import annotations

import json
import os
import time
import uuid

import httpx
import psycopg
import pytest

from helpers import Datos, check, expect_error, one

CANAL = "gym_cambios"


def registrar(conn, doc, login, pwd="clave12345", email=None, telefono=None, nombres="Nuevo", apellidos="Cliente"):
    r = conn.execute(
        "CALL sp_registrar_cliente(%s::varchar, %s::varchar, %s::varchar, %s::varchar, %s::varchar, "
        "%s::varchar, %s::text, NULL, NULL)",
        (doc, nombres, apellidos, email or f"{login.strip()}@qa.test", telefono, login, pwd)).fetchone()
    return r[0], r[1]  # id_socio, id_usuario


def _tag() -> str:
    return uuid.uuid4().hex[:8]


# =============================================================== sp_registrar_cliente (BD)


def test_registro_crea_socio_y_usuario_cliente(db):
    """R28: socio + usuario cliente en una llamada; contraseña en bcrypt; puede autenticarse."""
    t = _tag()
    id_socio, id_usuario = registrar(db, f"R{t}", f"  reg_{t}  ", telefono="  ", nombres="  Laura ")
    s = db.execute("SELECT nombres, telefono, activo FROM socios WHERE id_socio = %s", (id_socio,)).fetchone()
    check(s == ("Laura", None, True), "R28", f"socio mal normalizado: {s}")
    u = db.execute("SELECT login, rol, id_socio, activo, password_hash LIKE '$2%%' FROM usuarios WHERE id_usuario = %s",
                   (id_usuario,)).fetchone()
    check(u == (f"reg_{t}", "cliente", id_socio, True, True), "R28/R22", f"usuario inesperado: {u}")
    a = db.execute("SELECT id_usuario, rol, id_socio FROM fn_autenticar(%s::varchar, %s::text)",
                   (f"REG_{t}", "clave12345")).fetchone()
    check(a == (id_usuario, "cliente", id_socio), "R21", f"fn_autenticar no reconoce al registrado: {a}")
    check(one(db, "SELECT count(*) FROM membresias WHERE id_socio = %s", (id_socio,)) == 0,
          "R28", "el registro no debe vender membresía")


@pytest.mark.parametrize("caso,sqlstate", [
    ("login_invalido", "23514"),
    ("password_corta", "23514"),
    ("login_repetido", "23505"),
    ("email_invalido", "23514"),
])
def test_registro_es_atomico(db, caso, sqlstate):
    """R28: si falla la creación del usuario (o del socio) no queda un socio huérfano."""
    t = _tag()
    registrar(db, f"A{t}", f"ya_{t}")
    doc, login, pwd, email = f"B{t}", f"nuevo_{t}", "clave12345", None
    if caso == "login_invalido":
        login = "con espacio"
    elif caso == "password_corta":
        pwd = "corta"
    elif caso == "login_repetido":
        login = f"YA_{t}"            # el login no distingue mayúsculas
    elif caso == "email_invalido":
        email = "sin-arroba"
    with expect_error(db, sqlstate, "R28", caso):
        registrar(db, doc, login, pwd, email=email)
    check(one(db, "SELECT count(*) FROM socios WHERE documento = %s", (doc,)) == 0,
          "R28", f"{caso}: quedó el socio sin usuario")


def test_registro_documento_o_email_repetido(db):
    t = _tag()
    registrar(db, f"C{t}", f"c1_{t}", email=f"c_{t}@qa.test")
    with expect_error(db, "23505", "R28", "documento repetido"):
        registrar(db, f"C{t}", f"c2_{t}")
    with expect_error(db, "23505", "R28", "email repetido"):
        registrar(db, f"D{t}", f"c3_{t}", email=f"c_{t}@qa.test")


@pytest.mark.gym_api
def test_gym_api_solo_registra_por_el_procedimiento(api_dsn):
    """R23/R28: sin rol, gym_api puede ejecutar sp_registrar_cliente pero no escribir en socios."""
    with psycopg.connect(api_dsn, autocommit=False) as c:
        try:
            t = _tag()
            id_socio, _ = registrar(c, f"E{t}", f"api_{t}")
            check(id_socio > 0, "R28", "gym_api no pudo registrar")
            with expect_error(c, "42501", "R23", "INSERT directo en socios como gym_api"):
                c.execute("INSERT INTO socios (documento, nombres, apellidos, email) VALUES ('x','x','x','x@x.co')")
            with expect_error(c, "42501", "R23", "sp_crear_usuario como gym_api"):
                c.execute("CALL sp_crear_usuario('otro_x'::varchar, 'clave12345'::text, 'admin'::varchar, NULL, NULL)")
        finally:
            c.rollback()


# =============================================================== LISTEN / NOTIFY (BD)


@pytest.fixture
def oyente(test_db):
    c = psycopg.connect(test_db["dsn"], autocommit=True)
    c.execute(f"LISTEN {CANAL}")
    yield c
    c.close()


def _avisos(conn, espera=3.0, cuantos=50):
    return [json.loads(n.payload) for n in conn.notifies(timeout=espera, stop_after=cuantos)]


def test_notify_al_confirmar_con_payload_sin_datos_personales(test_db, oyente):
    """R29: cada cambio confirmado avisa {tabla, op, id_clase} y nada más."""
    with psycopg.connect(test_db["dsn"], autocommit=False) as c:
        d = Datos(c)
        id_clase = d.clase(dia=2, cupo=5)
        id_socio = d.socio()
        d.membresia(id_socio, d.plan(), 0)
        c.execute("INSERT INTO reservas (id_socio, id_clase) VALUES (%s, %s)", (id_socio, id_clase))
        c.commit()
    avisos = _avisos(oyente, espera=2)
    check(all(set(a) == {"tabla", "op", "id_clase"} for a in avisos), "R29", f"payload con campos extra: {avisos}")
    tablas = {(a["tabla"], a["op"]) for a in avisos}
    check({("clases", "INSERT"), ("socios", "INSERT")} <= tablas, "R29", f"faltan avisos: {tablas}")
    r = [a for a in avisos if a["tabla"] == "reservas"]
    check(r == [{"tabla": "reservas", "op": "INSERT", "id_clase": id_clase}], "R29",
          f"aviso de reserva inesperado: {r}")


def test_sin_notify_si_se_revierte(test_db, oyente):
    """R29: NOTIFY es transaccional; un ROLLBACK no avisa (las pantallas no muestran fantasmas)."""
    with psycopg.connect(test_db["dsn"], autocommit=False) as c:
        Datos(c).plan()
        c.rollback()
    check(_avisos(oyente, espera=1) == [], "R29", "un cambio revertido generó aviso")


@pytest.mark.parametrize("tabla", ["reservas", "clases", "membresias", "pagos", "planes", "socios", "usuarios"])
def test_trigger_notificar_existe(db, tabla):
    r = db.execute("""SELECT t.tgenabled, p.proname FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid
                      WHERE t.tgrelid = %s::regclass AND t.tgname = %s""", (tabla, f"trg_{tabla}_notificar")).fetchone()
    check(r is not None and r[0] == "O" and r[1] == "fn_trg_notificar_cambio", "R29",
          f"trg_{tabla}_notificar ausente o deshabilitado: {r}")


# =============================================================== API HTTP

API_URL = os.environ.get("API_URL")


@pytest.fixture(scope="module")
def api():
    if not API_URL:
        pytest.skip("API_URL no definida: pruebas HTTP sin ejecutar")
    c = httpx.Client(base_url=API_URL, timeout=15)
    try:
        c.get("/health")
    except httpx.TransportError as e:
        pytest.skip(f"API no accesible en {API_URL}: {e}")
    yield c
    c.close()


def _cuerpo(t, **cambios):
    b = {"documento": f"W{t}", "nombres": "Web", "apellidos": f"Cliente {t}", "email": f"web_{t}@qa.test",
         "telefono": None, "login": f"web_{t}", "password": "clave12345"}
    b.update(cambios)
    return b


@pytest.mark.api
def test_api_registro_devuelve_token_de_cliente(api):
    t = _tag()
    r = api.post("/auth/registro", json=_cuerpo(t))
    check(r.status_code == 201, "R28", f"registro devolvió {r.status_code}: {r.text[:200]}")
    j = r.json()
    check(j["rol"] == "cliente" and j["id_socio"], "R28", f"token inesperado: {j}")
    h = {"Authorization": f"Bearer {j['access_token']}"}
    cuenta = api.get("/me/estado-cuenta", headers=h).json()
    check(cuenta["socio"]["documento"] == f"W{t}" and cuenta["id_membresia_vigente"] is None, "R28",
          f"estado de cuenta inesperado: {cuenta}")
    r2 = api.post("/auth/login", json={"login": f"web_{t}", "password": "clave12345"})
    check(r2.status_code == 200, "R21", "no puede iniciar sesión tras registrarse")
    r3 = api.post("/auth/registro", json=_cuerpo(t, login=f"otro_{t}"))
    check(r3.status_code == 409 and r3.json()["error"] == "23505", "R28", f"duplicado: {r3.status_code} {r3.text}")
    # un cliente recién registrado no ve a otros socios (RLS)
    r4 = api.get("/socios", headers=h)
    check(r4.status_code == 200 and [s["id_socio"] for s in r4.json()] == [j["id_socio"]], "R24",
          f"el registrado ve socios ajenos: {r4.text[:200]}")


@pytest.mark.api
@pytest.mark.parametrize("cambio,estado", [
    ({"rol": "admin"}, 422),               # extra='forbid': nadie se registra como admin
    ({"id_socio": 1}, 422),
    ({"password": "corta"}, 422),
    ({"login": "x y"}, 422),
    ({"email": "sin-arroba"}, 422),
])
def test_api_registro_rechaza(api, cambio, estado):
    t = _tag()
    r = api.post("/auth/registro", json=_cuerpo(t, **cambio))
    check(r.status_code == estado, "R28", f"{cambio}: {r.status_code} {r.text[:200]}")
    check(api.post("/auth/login", json={"login": f"web_{t}", "password": "clave12345"}).status_code == 401,
          "R28", f"{cambio}: quedó un usuario creado")


@pytest.mark.api
def test_api_eventos_exige_token(api):
    check(api.get("/eventos").status_code == 401, "R29", "/eventos sin token no devolvió 401")


@pytest.mark.api
def test_api_eventos_reenvia_notify(api):
    """R29 extremo a extremo: un cambio confirmado por otro usuario llega por SSE."""
    t = _tag()
    tok = api.post("/auth/registro", json=_cuerpo(t)).json()["access_token"]
    eventos = []
    with httpx.Client(base_url=API_URL, timeout=httpx.Timeout(20, read=20)) as sse:
        with sse.stream("GET", "/eventos", headers={"Authorization": f"Bearer {tok}"}) as r:
            check(r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream"), "R29",
                  f"/eventos: {r.status_code} {r.headers.get('content-type')}")
            limite = time.monotonic() + 15
            evento = None
            for linea in r.iter_lines():
                if linea.startswith("event:"):
                    evento = linea[6:].strip()
                elif linea.startswith("data:"):
                    if evento == "listo":   # suscrito: otro usuario provoca un cambio
                        u = _tag()
                        check(api.post("/auth/registro", json=_cuerpo(u)).status_code == 201, "R28", "registro")
                    elif evento == "cambio":
                        eventos.append(json.loads(linea[5:]))
                        if {"socios", "usuarios"} <= {e["tabla"] for e in eventos}:
                            break
                if time.monotonic() > limite:
                    break
    check({("socios", "INSERT"), ("usuarios", "INSERT")} <= {(e["tabla"], e["op"]) for e in eventos}, "R29",
          f"no llegaron los avisos del registro por SSE: {eventos}")
