"""Sube a Xubio el asiento de provisión de IIBB de un cliente, en segundo plano y de a uno por vez.

Lo que quedó cargado se anota en datos/provision_xubio.json para mostrarlo en la página. El bot,
además, se fija en Xubio que el asiento del mes no esté antes de cargarlo.
"""

from __future__ import annotations

import threading
from datetime import datetime

from . import almacen, credenciales, provision
from .bots import xubio_asiento
from .bots.comun import Cancelado, Pedido, explicar

ARCHIVO = "provision_xubio.json"

_candado = threading.Lock()
_cancelar = threading.Event()
_captura: dict[str, bytes] = {}  # Solo en memoria: la pantalla muestra datos del cliente.
_estado: dict = {"activa": False, "liquidacion": None, "periodo": None, "estado": "", "detalle": "", "registro": [], "captura": False}


def estado() -> dict:
    with _candado:
        return {**_estado, "registro": list(_estado["registro"][-100:]), "subidos": subidos()}


def subidos() -> dict:
    """Por liquidación: qué asiento quedó cargado y cuándo."""
    return almacen._leer(almacen.DATOS / ARCHIVO, {})


def captura() -> bytes | None:
    return _captura.get("ultima")


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["registro"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto})


def iniciar(periodo: str, liquidacion_id: str) -> None:
    bloque = next((c for c in provision.del_mes(periodo) if c["id"] == liquidacion_id), None)
    if not bloque:
        raise ValueError("Esa liquidación no es de este mes.")
    if bloque["anticipo"] <= 0:
        raise ValueError("El anticipo del mes es 0: no hay provisión para subir.")
    cuenta = credenciales.leer(credenciales.XUBIO)
    if not cuenta:
        raise ValueError("Falta cargar la clave de Xubio en Clientes.")
    with _candado:
        if _estado["activa"]:
            raise ValueError("Ya se está subiendo un asiento: esperá a que termine.")
        _cancelar.clear()
        _captura.clear()
        _estado.update(activa=True, liquidacion=liquidacion_id, periodo=periodo, estado="procesando", detalle="", registro=[], captura=False)
    pedido = Pedido(cliente=bloque["cliente"], cuit=bloque["cuit"], periodo=periodo, usuario=cuenta[0], clave=cuenta[1],
                    avisar=lambda t: _anotar(t), cancelar=_cancelar)
    threading.Thread(target=_correr, args=(pedido, bloque), daemon=True).start()


def _correr(pedido: Pedido, bloque: dict) -> None:
    situacion, detalle = "error", ""
    try:
        detalle = xubio_asiento.cargar(pedido, bloque["anticipo"], guardar=True)
        situacion = "ok"
        with almacen.candado:
            lista = subidos()
            lista[bloque["id"]] = {"periodo": pedido.periodo, "importe": bloque["anticipo"], "detalle": detalle,
                                   "cuando": datetime.now().isoformat(timespec="seconds")}
            almacen._escribir(almacen.DATOS / ARCHIVO, lista)
    except Cancelado:
        situacion, detalle = "cancelado", "Se canceló antes de guardar."
    except Exception as e:
        detalle = explicar(e, pedido.ultimo_paso)
    finally:
        if pedido.captura:
            _captura["ultima"] = pedido.captura
        with _candado:
            _estado.update(activa=False, estado=situacion, detalle=detalle, captura=bool(pedido.captura))
