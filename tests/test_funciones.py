"""Funciones (6.1): fn_membresia_vigente (R07, R20), fn_cupos_disponibles (R10),
fn_autenticar (R21) y auxiliares de sesión. Entradas válidas, inválidas y de frontera."""
from datetime import timedelta

import pytest

from helpers import as_role, check, expect_error, one, rows

# ------------------------------------------------------- fn_membresia_vigente


def vigente(db, socio, fecha=None):
    if fecha is None:
        return one(db, "SELECT fn_membresia_vigente(%s::int)", (socio,))
    return one(db, "SELECT fn_membresia_vigente(%s::int, %s::date)", (socio, fecha))


def test_vigente_fronteras_inclusivas(db, datos):
    """R07: vigente si estado='activa' y fecha_inicio <= F <= fecha_fin."""
    s = datos.socio()
    p = datos.plan(duracion=30)
    m = datos.membresia(s, p, -5)                 # [hoy-5, hoy+24]
    h = datos.hoy
    casos = [(-6, None), (-5, m), (0, m), (24, m), (25, None)]
    for off, esperado in casos:
        got = vigente(db, s, h + timedelta(days=off))
        check(got == esperado, "R07", f"fn_membresia_vigente en hoy{off:+d} devolvió {got}, esperado {esperado}")
    check(vigente(db, s) == m, "R07", "sin fecha debe evaluar hoy")


def test_vigente_elige_la_que_cubre_la_fecha(db, datos):
    s = datos.socio()
    p = datos.plan(duracion=30)
    m1 = datos.membresia(s, p, 0)                 # [hoy, hoy+29]
    m2 = datos.membresia(s, p, 30)                # [hoy+30, hoy+59]
    check(vigente(db, s, datos.dia(29)) == m1, "R07", "hoy+29 debe ser la primera")
    check(vigente(db, s, datos.dia(30)) == m2, "R07", "hoy+30 debe ser la renovación")


def test_vigente_cancelada_y_entradas_invalidas(db, datos):
    s = datos.socio()
    m = datos.membresia(s, datos.plan(), 0)
    db.execute("UPDATE membresias SET estado = 'cancelada' WHERE id_membresia = %s", (m,))
    check(vigente(db, s) is None, "R07", "una membresía cancelada no es vigente")
    check(vigente(db, -1) is None, "6.1", "socio inexistente debe devolver NULL sin error")
    check(one(db, "SELECT fn_membresia_vigente(NULL::int, NULL::date)") is None, "6.1", "NULL debe devolver NULL")


def _tz_con_otra_fecha(db):
    """Zona horaria de sesión cuya fecha actual difiere de la de Bogotá ahora mismo."""
    for tz in ("Pacific/Kiritimati", "Etc/GMT+12", "UTC"):
        db.execute("SELECT set_config('TimeZone', %s, true)", (tz,))
        if one(db, "SELECT CURRENT_DATE <> (now() AT TIME ZONE 'America/Bogota')::date"):
            return tz
    pytest.skip("no se encontró zona con fecha distinta a Bogotá (no debería ocurrir)")


def test_vigente_por_defecto_usa_fecha_de_bogota(db, datos):
    """R20: la fecha por defecto es la de America/Bogota, no la de la sesión.

    Nota: la firma del modelo dice DEFAULT CURRENT_DATE, que depende de la zona de
    la sesión; si la implementación la copia literalmente, esta prueba lo detecta.
    """
    s1, s2 = datos.socio(), datos.socio()
    p = datos.plan(duracion=30)
    termina_hoy = datos.membresia(s1, p, -29)     # [hoy-29, hoy]
    empieza_hoy = datos.membresia(s2, p, 0)       # [hoy, hoy+29]
    tz = _tz_con_otra_fecha(db)
    check(vigente(db, s1) == termina_hoy, "R20",
          f"con TimeZone={tz}, la membresía que termina hoy (Bogotá) no se considera vigente")
    check(vigente(db, s2) == empieza_hoy, "R20",
          f"con TimeZone={tz}, la membresía que empieza hoy (Bogotá) no se considera vigente")


# ------------------------------------------------------- fn_cupos_disponibles


def cupos(db, clase):
    return one(db, "SELECT fn_cupos_disponibles(%s::int)", (clase,))


def test_cupos_cuenta_estados_que_ocupan(db, datos):
    """R10: ocupan cupo confirmada, asistio y no_asistio; cancelada no."""
    c = datos.clase(dia=3, cupo=5)
    check(cupos(db, c) == 5, "R10", "clase sin reservas debe tener 5 cupos")
    datos.reserva(datos.socio_vigente(), c)                       # confirmada
    datos.reserva_forzada(datos.socio(), c, "cancelada")
    datos.reserva_forzada(datos.socio(), c, "asistio")
    datos.reserva_forzada(datos.socio(), c, "no_asistio")
    check(cupos(db, c) == 2, "R10", f"5 - 3 ocupadas = 2; devolvió {cupos(db, c)}")


def test_cupos_lleno_cancelada_e_inexistente(db, datos):
    c = datos.clase(dia=3, cupo=1)
    datos.reserva(datos.socio_vigente(), c)
    check(cupos(db, c) == 0, "R10", "clase llena debe dar 0")
    c2 = datos.clase(dia=3, cupo=4)
    db.execute("UPDATE clases SET estado='cancelada', motivo_cancelacion='qa' WHERE id_clase=%s", (c2,))
    check(cupos(db, c2) == 0, "6.1", "clase cancelada debe dar 0")
    with expect_error(db, "GY005", "GY005", "fn_cupos_disponibles de clase inexistente"):
        cupos(db, -1)


def test_cupos_global_para_el_cliente(db, datos):
    """6.1: es DEFINER; un cliente ve el conteo global aunque RLS le oculte reservas ajenas."""
    c = datos.clase(dia=3, cupo=3)
    datos.reserva(datos.socio_vigente(), c)
    datos.reserva(datos.socio_vigente(), c)
    otro = datos.socio()
    with as_role(db, "cliente", id_socio=otro):
        check(cupos(db, c) == 1, "R10/6.1", "el cliente debe ver 1 cupo (conteo global)")


# ------------------------------------------------------- fn_autenticar


def autenticar(db, login, password):
    return rows(db, "SELECT id_usuario, rol, id_socio FROM fn_autenticar(%s::varchar, %s::text)", (login, password))


def test_autenticar_valido_y_sin_mayusculas(db, datos):
    s = datos.socio()
    uid, login = datos.usuario("cliente", s, password="secreto99")
    check(autenticar(db, login, "secreto99") == [(uid, "cliente", s)], "R21", "credenciales válidas deben devolver 1 fila")
    check(autenticar(db, login.upper(), "secreto99") == [(uid, "cliente", s)], "R21/D12", "el login no distingue mayúsculas")
    uid_a, login_a = datos.usuario("admin", None, password="adminqa123")
    check(autenticar(db, login_a, "adminqa123") == [(uid_a, "admin", None)], "R21", "admin: id_socio NULL")


@pytest.mark.parametrize("caso", ["clave_erronea", "clave_mayusculas", "login_inexistente", "inactivo", "vacia"])
def test_autenticar_fallos_cero_filas(db, datos, caso):
    """R21: cero filas, sin error, ante cualquier fallo."""
    uid, login = datos.usuario("admin", None, password="correcta1")
    if caso == "inactivo":
        db.execute("UPDATE usuarios SET activo = false WHERE id_usuario = %s", (uid,))
    args = {"clave_erronea": (login, "mala"), "clave_mayusculas": (login, "CORRECTA1"),
            "login_inexistente": ("no_existe_" + datos.tag, "correcta1"),
            "inactivo": (login, "correcta1"), "vacia": (login, "")}[caso]
    check(autenticar(db, *args) == [], "R21", f"{caso}: debía devolver 0 filas")


# ------------------------------------------------------- auxiliares de sesión


def test_funciones_de_sesion(db):
    db.execute("SELECT set_config('app.id_socio', '', true), set_config('app.id_usuario', '', true)")
    check(one(db, "SELECT fn_id_socio_sesion()") is None, "R23", "'' debe dar NULL")
    check(one(db, "SELECT fn_id_usuario_sesion()") is None, "R23", "'' debe dar NULL")
    db.execute("SELECT set_config('app.id_socio', '42', true), set_config('app.id_usuario', '7', true)")
    check(one(db, "SELECT fn_id_socio_sesion()") == 42, "6.1", "debe leer app.id_socio")
    check(one(db, "SELECT fn_id_usuario_sesion()") == 7, "6.1", "debe leer app.id_usuario")
