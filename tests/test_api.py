"""Recorrido HTTP -> PostgreSQL (marca `api`).

Requiere:
  API_URL       URL base de la API (p. ej. http://app:8000).
  API_DB_DSN    DSN de superusuario a la base QUE USA LA API, para preparar datos propios
                y verificar el efecto en PostgreSQL. Los datos creados se borran al final.
Las pruebas con usuarios demo (marca `seed`) solo leen.

Contrato asumido (sección 1 del modelo): POST /auth/login devuelve un token Bearer
(clave access_token o token); POST /reservas recibe {id_socio, id_clase};
PATCH /reservas/{id} recibe {estado}; GET /socios/{id}/estado-cuenta; GET /clases/ocupacion.
"""
import os

import httpx
import psycopg
import pytest

from helpers import Datos, check, one

pytestmark = pytest.mark.api

API_URL = os.environ.get("API_URL")
API_DB_DSN = os.environ.get("API_DB_DSN")


@pytest.fixture(scope="module")
def api():
    if not API_URL:
        pytest.skip("API_URL no definida: pruebas HTTP sin ejecutar")
    c = httpx.Client(base_url=API_URL, timeout=15)
    try:
        c.get("/docs")
    except httpx.TransportError as e:
        pytest.skip(f"API no accesible en {API_URL}: {e}")
    yield c
    c.close()


def login(api, usuario, password):
    r = api.post("/auth/login", json={"login": usuario, "password": password})
    if r.status_code == 422:  # quizá OAuth2PasswordRequestForm
        r = api.post("/auth/login", data={"username": usuario, "password": password})
    return r


def token(api, usuario, password):
    r = login(api, usuario, password)
    check(r.status_code == 200, "R21", f"login de {usuario} devolvió {r.status_code}: {r.text[:200]}")
    j = r.json()
    t = j.get("access_token") or j.get("token")
    check(bool(t), "R21", f"la respuesta de login no trae token: {j}")
    return {"Authorization": f"Bearer {t}"}


def id_de(resp, *claves):
    j = resp.json()
    for k in claves:
        if isinstance(j, dict) and k in j:
            return j[k]
    pytest.fail(f"la respuesta no trae {claves}: {j}", pytrace=False)


# ------------------------------------------------------------------ usuarios demo (solo lectura)


@pytest.mark.seed
def test_login_demo_y_401(api):
    """R21: login sin mayúsculas; contraseña errónea, login inexistente -> 401."""
    token(api, "ANA", "ana12345")
    for u, p in [("ana", "mala"), ("nadie_qa", "x12345678"), ("admin", "")]:
        r = login(api, u, p)
        check(r.status_code == 401, "R21", f"login {u}/*** debía dar 401 y dio {r.status_code}")


@pytest.mark.seed
def test_sin_token_401(api):
    r = api.post("/reservas", json={"id_socio": 1, "id_clase": 1})
    check(r.status_code == 401, "7.1", f"POST /reservas sin token debía dar 401 y dio {r.status_code}")


@pytest.mark.seed
def test_ocupacion_visible_para_cliente(api):
    r = api.get("/clases/ocupacion", headers=token(api, "ana", "ana12345"))
    check(r.status_code == 200, "7.2", f"GET /clases/ocupacion como cliente dio {r.status_code}")


# ------------------------------------------------------------------ recorrido con datos propios


@pytest.fixture
def escenario(api):
    if not API_DB_DSN:
        pytest.skip("API_DB_DSN no definida: no se puede verificar el efecto en PostgreSQL")
    conn = psycopg.connect(API_DB_DSN, autocommit=True)
    d = Datos(conn)
    a, b = d.socio_vigente(nombres="QAapiA"), d.socio_vigente(nombres="QAapiB")
    c1 = d.clase(dia=3, hora="06:00", cupo=1)
    c2 = d.clase(dia=4, hora="06:00", cupo=5)
    ua, la = d.usuario("cliente", a, password="clienteA123")
    ub, lb = d.usuario("cliente", b, password="clienteB123")
    yield dict(conn=conn, d=d, a=a, b=b, c1=c1, c2=c2, la=la, lb=lb)
    # limpieza: hijos primero
    socios = [a, b]
    with conn.transaction():
        conn.execute("DELETE FROM reservas WHERE id_socio = ANY(%s) OR id_clase = ANY(%s)", (socios, [c1, c2]))
        conn.execute("DELETE FROM pagos WHERE id_membresia IN (SELECT id_membresia FROM membresias WHERE id_socio = ANY(%s))", (socios,))
        planes = [r[0] for r in conn.execute("SELECT id_plan FROM membresias WHERE id_socio = ANY(%s)", (socios,))]
        conn.execute("DELETE FROM membresias WHERE id_socio = ANY(%s)", (socios,))
        conn.execute("DELETE FROM usuarios WHERE id_socio = ANY(%s)", (socios,))
        conn.execute("DELETE FROM socios WHERE id_socio = ANY(%s)", (socios,))
        filas = conn.execute("DELETE FROM clases WHERE id_clase = ANY(%s) RETURNING id_instructor, id_sede, id_actividad",
                             ([c1, c2],)).fetchall()
        conn.execute("DELETE FROM instructores WHERE id_instructor = ANY(%s)", ([f[0] for f in filas],))
        conn.execute("DELETE FROM sedes WHERE id_sede = ANY(%s)", (list({f[1] for f in filas}),))
        conn.execute("DELETE FROM actividades WHERE id_actividad = ANY(%s)", (list({f[2] for f in filas}),))
        conn.execute("DELETE FROM planes WHERE id_plan = ANY(%s)", (planes,))
    conn.close()


def test_recorrido_login_reservar_y_verificar_en_bd(api, escenario):
    e = escenario
    conn, d = e["conn"], e["d"]
    ha = token(api, e["la"].upper(), "clienteA123")   # R21: sin mayúsculas
    hb = token(api, e["lb"], "clienteB123")

    # 1. Reserva válida -> fila confirmada en PostgreSQL
    r = api.post("/reservas", json={"id_socio": e["a"], "id_clase": e["c1"]}, headers=ha)
    check(r.status_code in (200, 201), "R17", f"POST /reservas válido dio {r.status_code}: {r.text[:300]}")
    rid = id_de(r, "id_reserva", "id")
    fila = conn.execute("SELECT id_socio, id_clase, estado FROM reservas WHERE id_reserva=%s", (rid,)).fetchone()
    check(fila == (e["a"], e["c1"], "confirmada"), "R17", f"en BD: {fila}")
    check(one(conn, "SELECT fn_cupos_disponibles(%s)", (e["c1"],)) == 0, "R10", "la clase debía quedar sin cupos")

    # 2. Repetir -> 409 (23505) sin segunda fila
    r = api.post("/reservas", json={"id_socio": e["a"], "id_clase": e["c1"]}, headers=ha)
    check(r.status_code == 409, "R14/23505", f"reserva duplicada dio {r.status_code}")
    check(d.ocupadas(e["c1"]) == 1, "R14", "se creó una segunda reserva activa")

    # 3. Error de negocio: B sobre clase llena -> 409 GY001, sin fila
    r = api.post("/reservas", json={"id_socio": e["b"], "id_clase": e["c1"]}, headers=hb)
    check(r.status_code == 409, "R10/GY001", f"clase llena dio {r.status_code}: {r.text[:300]}")
    check(one(conn, "SELECT count(*) FROM reservas WHERE id_socio=%s AND id_clase=%s", (e["b"], e["c1"])) == 0,
          "R10", "quedó una fila de B en la clase llena")
    check(d.ocupadas(e["c1"]) == 1, "R10", "cupo excedido vía HTTP")

    # 4. B reserva para A -> 403 GY008
    r = api.post("/reservas", json={"id_socio": e["a"], "id_clase": e["c2"]}, headers=hb)
    check(r.status_code == 403, "R25/GY008", f"reservar para otro socio dio {r.status_code}")
    check(d.ocupadas(e["c2"]) == 0, "R25", "se creó la reserva ajena")

    # 5. B consulta el estado de cuenta de A -> 404; el suyo -> 200
    r = api.get(f"/socios/{e['a']}/estado-cuenta", headers=hb)
    check(r.status_code == 404, "R24/D15", f"estado de cuenta ajeno dio {r.status_code}")
    r = api.get("/me/estado-cuenta", headers=hb)
    check(r.status_code == 200, "7.2", f"GET /me/estado-cuenta dio {r.status_code}")

    # 6. A intenta marcar su asistencia -> 403; luego cancela -> 200 y fecha_cancelacion en BD
    r = api.patch(f"/reservas/{rid}", json={"estado": "asistio"}, headers=ha)
    check(r.status_code == 403, "R25/42501", f"cliente marcando asistencia dio {r.status_code}")
    r = api.patch(f"/reservas/{rid}", json={"estado": "cancelada"}, headers=ha)
    check(r.status_code in (200, 204), "R17", f"cancelar propia reserva dio {r.status_code}: {r.text[:300]}")
    est, fc = conn.execute("SELECT estado, fecha_cancelacion FROM reservas WHERE id_reserva=%s", (rid,)).fetchone()
    check(est == "cancelada" and fc is not None, "R17", f"en BD tras cancelar: {est}, {fc}")
    check(one(conn, "SELECT fn_cupos_disponibles(%s)", (e["c1"],)) == 1, "R10", "el cupo no se liberó")
