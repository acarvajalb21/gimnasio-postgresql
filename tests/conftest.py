"""Fixtures de QA: base de datos exclusiva y efímera por sesión de pytest.

Variables de entorno (ver tests/README.md):
  TEST_DB_ADMIN_DSN  DSN de un superusuario del servidor de pruebas (obligatoria).
  GYM_API_PASSWORD   contraseña de gym_api (opcional; sin ella se omiten las
                     pruebas que se conectan como gym_api).
  GYM_SQL_DIR        carpeta de scripts (por defecto <repo>/sql).
  GYM_SQL_EXCLUDE    nombres de scripts a omitir, separados por comas (p. ej. 08_seed.sql).
  KEEP_TEST_DB=1     no borrar la base al terminar (depuración).
"""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import uuid

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from helpers import Datos

ROOT = pathlib.Path(__file__).resolve().parent.parent
SQL_DIR = pathlib.Path(os.environ.get("GYM_SQL_DIR", ROOT / "sql"))


def _admin_dsn() -> str:
    dsn = os.environ.get("TEST_DB_ADMIN_DSN")
    if not dsn:
        pytest.skip("TEST_DB_ADMIN_DSN no definida: no hay servidor de pruebas para la BD")
    return dsn


def _scripts():
    excluir = {x.strip() for x in os.environ.get("GYM_SQL_EXCLUDE", "").split(",") if x.strip()}
    files = sorted(p for p in SQL_DIR.glob("[0-9]*.sql") if p.is_file() and p.name not in excluir)
    if not files:
        pytest.skip(f"No hay scripts sql/[0-9]*.sql en {SQL_DIR}: pruebas de BD sin ejecutar")
    return files


def _run_script(dsn: str, path: pathlib.Path, api_password: str | None):
    texto = path.read_text(encoding="utf-8")
    if shutil.which("psql"):
        cmd = ["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-d", dsn, "-f", str(path)]
        if api_password:
            cmd[1:1] = ["-v", f"gym_api_password={api_password}"]
        r = subprocess.run(cmd, cwd=str(path.parent), capture_output=True, text=True,
                           env={**os.environ, "PGTZ": "UTC"})
        if r.returncode != 0:
            raise RuntimeError(f"Falló {path.name} con psql:\n{r.stderr[-4000:]}")
        return
    # Sin psql: solo admite scripts sin metacomandos.
    if any(linea.lstrip().startswith("\\") for linea in texto.splitlines()):
        raise RuntimeError(f"{path.name} usa metacomandos de psql y psql no está instalado")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(texto)


@pytest.fixture(scope="session")
def admin_dsn():
    return _admin_dsn()


@pytest.fixture(scope="session")
def api_password():
    return os.environ.get("GYM_API_PASSWORD") or None


@pytest.fixture(scope="session")
def test_db(admin_dsn, api_password):
    """Crea gimnasio_test_<hex>, ejecuta sql/[0-9]*.sql y la borra al final."""
    nombre = f"gimnasio_test_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(admin_dsn, autocommit=True) as c:
        c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(nombre)))
    dsn = make_conninfo(admin_dsn, dbname=nombre)
    try:
        for f in _scripts():
            _run_script(dsn, f, api_password)
        if api_password:
            # Equivalente al .sh de sql/ que fija la contraseña de gym_api.
            with psycopg.connect(dsn, autocommit=True) as c:
                c.execute(sql.SQL("ALTER ROLE gym_api WITH LOGIN PASSWORD {}").format(sql.Literal(api_password)))
        yield {"nombre": nombre, "dsn": dsn}
    finally:
        if os.environ.get("KEEP_TEST_DB") != "1":
            with psycopg.connect(admin_dsn, autocommit=True) as c:
                c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nombre)))


@pytest.fixture(scope="session")
def api_dsn(test_db, api_password):
    if not api_password:
        pytest.skip("GYM_API_PASSWORD no definida: se omiten pruebas que conectan como gym_api")
    d = conninfo_to_dict(test_db["dsn"])
    return make_conninfo(test_db["dsn"], user="gym_api", password=api_password,
                         host=d.get("host"), port=d.get("port"))


@pytest.fixture
def db(test_db):
    """Conexión de superusuario en UNA transacción que se revierte al final.

    Toda la prueba (datos + verificaciones) queda dentro de ella: repetible.
    """
    conn = psycopg.connect(test_db["dsn"], autocommit=False)
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture
def db_commit(test_db):
    """Conexión de superusuario en autocommit (datos visibles para otras conexiones).

    La base es exclusiva y se borra al final de la sesión; los nombres son únicos.
    """
    conn = psycopg.connect(test_db["dsn"], autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def datos(db):
    return Datos(db)


@pytest.fixture
def role_conn_factory(test_db, api_password):
    """Abre conexiones 'como la API': gym_api si hay contraseña; si no, superusuario.

    En ambos casos las pruebas hacen SET LOCAL ROLE gym_<rol>, así que los
    privilegios efectivos son los del rol de aplicación.
    """
    abiertas = []
    dsn = test_db["dsn"]
    if api_password:
        d = conninfo_to_dict(dsn)
        dsn = make_conninfo(dsn, user="gym_api", password=api_password,
                            host=d.get("host"), port=d.get("port"))

    def _abrir():
        c = psycopg.connect(dsn, autocommit=False)
        abiertas.append(c)
        return c

    yield _abrir
    for c in abiertas:
        try:
            c.rollback()
            c.close()
        except Exception:
            pass
