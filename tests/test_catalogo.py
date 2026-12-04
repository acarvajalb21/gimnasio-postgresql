"""Estructura y configuración de seguridad declaradas en el modelo (secciones 4, 6 y 7).

No ejecutan reglas de negocio; comprueban que los objetos existen con las
propiedades exigidas, para que un fallo posterior no se confunda con otra causa.
"""
import pytest

from helpers import check, one, rows

TABLAS = ["sedes", "planes", "socios", "usuarios", "membresias", "pagos",
          "instructores", "actividades", "clases", "reservas"]


def test_existen_las_10_tablas_y_son_de_gym_owner(db):
    encontrados = dict(rows(db, """
        SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = 'public' AND c.relkind = 'r'"""))
    for t in TABLAS:
        check(t in encontrados, "Sección 3", f"falta la tabla {t}")
        check(encontrados[t] == "gym_owner", "D21", f"{t} pertenece a {encontrados[t]}, no a gym_owner")


def test_extensiones(db):
    ext = {r[0] for r in rows(db, "SELECT extname FROM pg_extension")}
    check({"pgcrypto", "btree_gist"} <= ext, "7.1.5", f"faltan extensiones; hay {sorted(ext)}")


@pytest.mark.parametrize("tabla", ["socios", "membresias", "pagos", "reservas"])
def test_rls_habilitado_y_no_forzado(db, tabla):
    r = db.execute("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = %s::regclass",
                   (tabla,)).fetchone()
    check(r[0], "R24", f"RLS no habilitado en {tabla}")
    check(not r[1], "7.1.3", f"{tabla} tiene FORCE ROW LEVEL SECURITY; las funciones DEFINER no verían todo")


@pytest.mark.parametrize("tabla,trigger", [
    ("membresias", "trg_membresias_condiciones"),
    ("reservas", "trg_reservas_validar"),
    ("clases", "trg_clases_validar_cupo"),
    ("clases", "trg_clases_validar_recursos"),
    ("reservas", "trg_reservas_notificar"),
    ("socios", "trg_socios_notificar"),
])
def test_triggers_existen(db, tabla, trigger):
    n = one(db, "SELECT count(*) FROM pg_trigger WHERE tgrelid = %s::regclass AND tgname = %s AND NOT tgisinternal",
            (tabla, trigger))
    check(n == 1, "6.4", f"no existe el trigger {trigger} en {tabla}")


# nombre, prokind, security definer esperado
OBJETOS = [
    ("fn_membresia_vigente", "f", False),
    ("fn_cupos_disponibles", "f", True),
    ("fn_autenticar", "f", True),
    ("fn_id_socio_sesion", "f", None),
    ("fn_id_usuario_sesion", "f", None),
    ("sp_vender_membresia", "p", True),
    ("sp_reservar_clase", "p", False),
    ("sp_cancelar_clase", "p", False),
    ("sp_cancelar_membresia", "p", False),
    ("sp_crear_usuario", "p", True),
    ("sp_registrar_cliente", "p", True),
    ("fn_trg_notificar_cambio", "f", False),
    ("fn_trg_reservas_validar", "f", True),
    ("fn_trg_clases_validar_cupo", "f", True),
    ("fn_trg_membresias_condiciones", "f", False),
]


@pytest.mark.parametrize("nombre,kind,definer", OBJETOS)
def test_objetos_programables(db, nombre, kind, definer):
    r = db.execute("""
        SELECT p.prokind, p.prosecdef, pg_get_userbyid(p.proowner), p.proconfig,
               EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
                       WHERE a.grantee = 0 AND a.privilege_type = 'EXECUTE')
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public' AND p.proname = %s""", (nombre,)).fetchall()
    check(len(r) == 1, "6", f"{nombre}: se esperaba 1 objeto y hay {len(r)}")
    prokind, secdef, owner, config, publico = r[0]
    check(prokind == kind, "6", f"{nombre}: prokind {prokind}, esperado {kind}")
    if definer is not None:
        check(secdef == definer, "6", f"{nombre}: SECURITY {'DEFINER' if secdef else 'INVOKER'} no coincide con el modelo")
    check(owner == "gym_owner", "6/D21", f"{nombre} pertenece a {owner}")
    if secdef:
        sp = [c for c in (config or []) if c.startswith("search_path=")]
        check(sp and "pg_temp" in sp[0] and "public" in sp[0], "6",
              f"{nombre} es SECURITY DEFINER sin SET search_path = public, pg_temp ({config})")
    check(not publico, "7.1.4", f"{nombre} conserva EXECUTE para PUBLIC")


def test_vistas_security_invoker(db):
    opts = dict(rows(db, """SELECT relname, coalesce(array_to_string(reloptions, ','), '')
                            FROM pg_class WHERE relname IN ('vw_ocupacion_clases','vw_membresias_estado')"""))
    check("vw_ocupacion_clases" in opts and "vw_membresias_estado" in opts, "6.3", f"faltan vistas: {opts}")
    check("security_invoker=true" not in opts["vw_ocupacion_clases"].lower()
          and "security_invoker=on" not in opts["vw_ocupacion_clases"].lower(),
          "6.3", "vw_ocupacion_clases debe tener security_invoker = off (conteos globales)")
    o = opts["vw_membresias_estado"].lower()
    check("security_invoker=true" in o or "security_invoker=on" in o, "6.3",
          f"vw_membresias_estado debe tener security_invoker = on; reloptions={o!r}")


def test_roles_y_membresia_de_gym_api(db):
    r = dict((n, (l, s)) for n, l, s in rows(db, """
        SELECT rolname, rolcanlogin, rolsuper FROM pg_roles
        WHERE rolname IN ('gym_owner','gym_admin','gym_recepcion','gym_cliente','gym_api')"""))
    check(len(r) == 5, "7.1", f"faltan roles: {sorted(r)}")
    for rol in ("gym_owner", "gym_admin", "gym_recepcion", "gym_cliente"):
        check(not r[rol][0], "7.1", f"{rol} debería ser NOLOGIN")
    check(r["gym_api"][0] and not r["gym_api"][1], "7.1", "gym_api debe ser LOGIN y no superusuario")
    m = dict((g, (i, s)) for g, i, s in rows(db, """
        SELECT pg_get_userbyid(roleid), inherit_option, set_option FROM pg_auth_members
        WHERE member = 'gym_api'::regrole"""))
    for rol in ("gym_admin", "gym_recepcion", "gym_cliente"):
        check(rol in m, "7.1.1", f"gym_api no es miembro de {rol}")
        check(m[rol] == (False, True), "R23/7.1.1",
              f"gym_api en {rol}: inherit={m[rol][0]} set={m[rol][1]}; se esperaba INHERIT FALSE, SET TRUE")
    check("gym_owner" not in m, "7.1", "gym_api no debe poder asumir gym_owner")


def test_password_hash_nunca_en_claro(db):
    n = one(db, "SELECT count(*) FROM usuarios WHERE password_hash NOT LIKE '$2%'")
    check(n == 0, "R22/4.4", f"{n} usuarios con password_hash que no es bcrypt")
