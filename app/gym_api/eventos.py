"""Avisos en tiempo real: PostgreSQL LISTEN/NOTIFY -> Server-Sent Events.

Los triggers trg_<tabla>_notificar publican en el canal 'gym_cambios' cada cambio
confirmado (sin datos personales). Un hilo mantiene UNA conexión dedicada con
LISTEN y reparte cada aviso a las colas de los navegadores conectados a
GET /eventos. Cada navegador vuelve a consultar por la API con su propio rol y RLS.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .db import conninfo
from .rutas.comun import UsuarioActual

log = logging.getLogger("gym_api.eventos")
CANAL = "gym_cambios"
router = APIRouter()


class Difusor:
    def __init__(self) -> None:
        self._colas: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def iniciar(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._parar.clear()
        self._hilo = threading.Thread(target=self._escuchar, name="listen-gym_cambios", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()

    def suscribir(self) -> asyncio.Queue:
        cola: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._colas.add(cola)
        return cola

    def cancelar(self, cola: asyncio.Queue) -> None:
        self._colas.discard(cola)

    def _escuchar(self) -> None:
        # LISTEN no requiere privilegios: gym_api escucha sin asumir ningún rol.
        while not self._parar.is_set():
            try:
                with psycopg.connect(conninfo("gym_api_listen"), autocommit=True) as conn:
                    conn.execute(f"LISTEN {CANAL}")
                    log.info("Escuchando el canal %s", CANAL)
                    while not self._parar.is_set():
                        for aviso in conn.notifies(timeout=5):
                            self._repartir(aviso.payload)
            except Exception as e:  # la base aún no está lista, reinicio, etc.
                log.warning("LISTEN %s interrumpido (%s); reintento en 3 s", CANAL, type(e).__name__)
                self._parar.wait(3)

    def _repartir(self, payload: str) -> None:
        if self._loop is None:
            return
        for cola in list(self._colas):
            self._loop.call_soon_threadsafe(_poner, cola, payload)


def _poner(cola: asyncio.Queue, payload: str) -> None:
    try:
        cola.put_nowait(payload)
    except asyncio.QueueFull:  # navegador lento: se descarta; el siguiente aviso lo pone al día
        pass


difusor = Difusor()


@router.get("/eventos", tags=["sistema"], summary="Avisos en tiempo real de cambios en la base (SSE)",
            description="Flujo text/event-stream. Cada evento 'cambio' trae {tabla, op, id_clase} sin datos "
                        "personales; el cliente vuelve a consultar lo que muestra. Requiere token.")
async def eventos(request: Request, u: UsuarioActual):
    cola = difusor.suscribir()

    async def flujo():
        try:
            yield "retry: 3000\n\n"
            yield f"event: listo\ndata: {json.dumps({'canal': CANAL})}\n\n"
            while not await request.is_disconnected():
                try:
                    payload = await asyncio.wait_for(cola.get(), timeout=15)
                    yield f"event: cambio\ndata: {payload}\n\n"
                except asyncio.TimeoutError:
                    yield ": latido\n\n"  # mantiene viva la conexión
        finally:
            difusor.cancelar(cola)

    return StreamingResponse(flujo(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
