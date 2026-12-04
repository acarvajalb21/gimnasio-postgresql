"""Punto de entrada.  Arranque (desde app/):  uvicorn gym_api.main:app --host 0.0.0.0 --port 8000"""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import errores, eventos
from .config import config
from .db import abrir_pool, cerrar_pool, conexion_api
from .rutas import catalogos, clases, cuentas, reservas, usuarios

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    config()        # falla al arrancar si faltan GYM_API_PASSWORD o JWT_SECRET
    abrir_pool()
    eventos.difusor.iniciar(asyncio.get_running_loop())   # LISTEN gym_cambios
    yield
    eventos.difusor.detener()
    cerrar_pool()


app = FastAPI(
    title="API PULSAR Fitness Lab",
    version="1.0.0",
    description="Membresías y clases de cupo limitado sobre PostgreSQL 16. Las reglas de negocio y los "
                "permisos los aplica la base (triggers, procedimientos, GRANT y RLS); la API asume el rol "
                "del usuario en cada transacción y traduce los errores a HTTP. Use **Authorize** con un "
                "usuario demo (p. ej. ana / ana12345).",
    lifespan=lifespan,
)
errores.registrar(app)


@app.middleware("http")
async def json_utf8(request, call_next):
    """Declara charset=utf-8 en las respuestas JSON: Windows PowerShell 5.1 (Invoke-RestMethod)
    decodifica como ISO-8859-1 si falta, y las tildes salen como 'BogotÃ¡'."""
    respuesta = await call_next(request)
    if respuesta.headers.get("content-type") == "application/json":
        respuesta.headers["content-type"] = "application/json; charset=utf-8"
    return respuesta

app.include_router(usuarios.router)
app.include_router(clases.router)
app.include_router(reservas.router)
app.include_router(cuentas.router)
app.include_router(catalogos.router)
app.include_router(eventos.router)


def _ping() -> None:
    with conexion_api(timeout=3) as cur:
        cur.execute("SELECT 1")


@app.get("/health", tags=["sistema"], summary="Estado de la API y de la conexión a la base")
async def health():
    try:
        await run_in_threadpool(_ping)
    except Exception:
        return JSONResponse(status_code=503, content={"estado": "degradado", "base_de_datos": "no disponible"})
    return {"estado": "ok", "base_de_datos": "ok"}


# Interfaz web (PULSAR Fitness Lab) en la raíz. Se monta al final para que las rutas de la API
# tengan prioridad: "/" sirve web/index.html y el resto de rutas siguen siendo la API.
_WEB = Path(__file__).resolve().parent.parent / "web"
if _WEB.is_dir():
    app.mount("/", StaticFiles(directory=_WEB, html=True), name="web")
