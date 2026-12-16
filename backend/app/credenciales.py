"""Claves de AGIP, ARBA, ARCA (por cliente) y Xubio (la del estudio).

Van al Administrador de credenciales de Windows, nunca a `datos/` ni a los
registros. La API solo dice si están cargadas: no las devuelve.
"""

from __future__ import annotations

import os

import keyring
from keyring.errors import PasswordDeleteError

SERVICIO = os.environ.get("LIQUIDACION_CLAVES", "Liquidacion IVA-IIBB")
SISTEMAS = ("agip", "arba", "arca")
XUBIO = "xubio"


def _cuenta(sistema: str, cliente_id: str | None) -> str:
    return XUBIO if sistema == XUBIO else f"{cliente_id}:{sistema}"


def guardar(sistema: str, usuario: str, clave: str, cliente_id: str | None = None) -> None:
    cuenta = _cuenta(sistema, cliente_id)
    keyring.set_password(SERVICIO, f"{cuenta}:usuario", usuario)
    keyring.set_password(SERVICIO, f"{cuenta}:clave", clave)


def leer(sistema: str, cliente_id: str | None = None) -> tuple[str, str] | None:
    """Para los bots. No se expone en la API."""
    cuenta = _cuenta(sistema, cliente_id)
    usuario = keyring.get_password(SERVICIO, f"{cuenta}:usuario")
    clave = keyring.get_password(SERVICIO, f"{cuenta}:clave")
    return (usuario, clave) if usuario and clave else None


def estado(sistema: str, cliente_id: str | None = None) -> dict:
    datos = leer(sistema, cliente_id)
    return {"usuario": datos[0] if datos else "", "cargada": bool(datos)}


def borrar(sistema: str, cliente_id: str | None = None) -> None:
    for parte in ("usuario", "clave"):
        try:
            keyring.delete_password(SERVICIO, f"{_cuenta(sistema, cliente_id)}:{parte}")
        except PasswordDeleteError:
            pass
