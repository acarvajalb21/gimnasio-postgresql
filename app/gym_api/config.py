"""Configuración leída de variables de entorno (ninguna credencial en el código)."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache

log = logging.getLogger("gym_api")


@dataclass(frozen=True)
class Config:
    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    jwt_secret: str
    token_ttl_minutes: int


def _obligatoria(nombre: str) -> str:
    valor = os.environ.get(nombre, "")
    if not valor:
        raise RuntimeError(f"Falta la variable de entorno obligatoria {nombre}")
    return valor


def _entero(nombre: str, defecto: int, minimo: int = 1) -> int:
    texto = os.environ.get(nombre, "").strip()
    if not texto:
        return defecto
    try:
        valor = int(texto)
    except ValueError as e:
        raise RuntimeError(f"La variable {nombre} debe ser un entero") from e
    if valor < minimo:
        raise RuntimeError(f"La variable {nombre} debe ser >= {minimo}")
    return valor


@lru_cache
def config() -> Config:
    cfg = Config(
        db_host=os.environ.get("DB_HOST", "db"),
        db_port=_entero("DB_PORT", 5432),
        db_name=os.environ.get("DB_NAME", "gimnasio"),
        db_user=os.environ.get("DB_USER", "gym_api"),
        db_password=_obligatoria("GYM_API_PASSWORD"),
        jwt_secret=_obligatoria("JWT_SECRET"),
        token_ttl_minutes=_entero("TOKEN_TTL_MINUTES", 60),
    )
    if len(cfg.jwt_secret) < 32:
        log.warning("JWT_SECRET tiene menos de 32 caracteres; use un secreto largo y aleatorio.")
    return cfg
