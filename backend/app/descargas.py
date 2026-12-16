"""Corre los bots en segundo plano, uno por vez, y carga lo que bajan."""

from __future__ import annotations

import threading
from datetime import datetime

from . import almacen, credenciales
from .bots import agip, arba, arca, xubio
from .bots.comun import Cancelado, FalloBot, Pedido
from .lectores import ArchivoInvalido, Lectura, leer

SITIOS = {"xubio": ("Xubio", xubio), "agip": ("AGIP", agip), "arba": ("ARBA", arba), "arca": ("ARCA", arca)}

_candado = threading.Lock()
_cancelar = threading.Event()
_estado: dict = {"activa": False, "liquidacion": None, "sitios": [], "registro": []}


def estado() -> dict:
    with _candado:
        return {**_estado, "sitios": [dict(s) for s in _estado["sitios"]], "registro": list(_estado["registro"][-200:])}


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["registro"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto})


def _marcar(sitio: str, situacion: str, detalle: str = "") -> None:
    with _candado:
        for s in _estado["sitios"]:
            if s["clave"] == sitio:
                s.update(estado=situacion, detalle=detalle)


def _cuenta(sitio: str, cliente_id: str) -> tuple[str, str] | None:
    return credenciales.leer(sitio, None if sitio == credenciales.XUBIO else cliente_id)


def iniciar(liquidacion_id: str, sitios: list[str]) -> None:
    liq = almacen.liquidacion(liquidacion_id)
    cliente = almacen.cliente(liq["cliente_id"])
    sitios = [s for s in SITIOS if s in sitios]
    if not sitios:
        raise ValueError("Elegí al menos un sitio.")
    faltan = [SITIOS[s][0] for s in sitios if not _cuenta(s, cliente["id"])]
    if faltan:
        raise ValueError(f"Falta cargar la clave de {', '.join(faltan)} en Clientes.")
    with _candado:
        if _estado["activa"]:
            raise ValueError("Ya hay una descarga en curso: esperá a que termine o cancelala.")
        _cancelar.clear()
        _estado.update(activa=True, liquidacion=liquidacion_id, registro=[],
                       sitios=[{"clave": s, "nombre": SITIOS[s][0], "estado": "pendiente", "detalle": ""} for s in sitios])
    threading.Thread(target=_correr, args=(liq, cliente, sitios), daemon=True).start()


def _correr(liq: dict, cliente: dict, sitios: list[str]) -> None:
    try:
        for sitio in sitios:
            if _cancelar.is_set():
                _marcar(sitio, "cancelado")
                continue
            _marcar(sitio, "procesando")
            try:
                _marcar(sitio, "ok", _bajar_y_cargar(sitio, liq, cliente))
            except Cancelado:
                _marcar(sitio, "cancelado")
            except (FalloBot, ArchivoInvalido, almacen.NoExiste) as e:
                _marcar(sitio, "error", str(e.args[0]))
            except Exception as e:
                if type(e).__name__ == "TargetClosedError":
                    _marcar(sitio, "error", "Se cerró la ventana de Chrome antes de terminar. "
                                            "Probá de nuevo y dejala abierta hasta que el bot la cierre.")
                    continue
                # El detalle técnico puede traer lo que se escribió en el formulario: no se muestra.
                _marcar(sitio, "error", f"{SITIOS[sitio][0]} no respondió como se esperaba ({type(e).__name__}). "
                                        "Probá de nuevo o cargá el archivo a mano.")
    finally:
        with _candado:
            _estado["activa"] = False


def _bajar_y_cargar(sitio: str, liq: dict, cliente: dict) -> str:
    nombre, bot = SITIOS[sitio]
    usuario, clave = _cuenta(sitio, cliente["id"])
    archivos = bot.bajar(Pedido(
        cliente=cliente["nombre"], cuit=cliente["cuit"], periodo=liq["periodo"], usuario=usuario, clave=clave,
        avisar=lambda t: _anotar(f"{nombre}: {t}"), cancelar=_cancelar))

    carpeta = almacen.DATOS / "descargas" / liq["id"]
    carpeta.mkdir(parents=True, exist_ok=True)
    lectura = Lectura()
    for archivo, datos in archivos:
        seguro = "".join(c for c in archivo if c.isalnum() or c in "._- ").strip()
        (carpeta / seguro).write_bytes(datos)
        lectura.sumar(leer(archivo, datos))
    if not lectura.clases:
        return "Sin movimientos en el mes"
    with almacen.candado:
        # Se vuelve a leer: la persona pudo cargar saldos mientras el bot trabajaba.
        actual = almacen.liquidacion(liq["id"])
        almacen.guardar_liquidacion(almacen.incorporar(actual, f"Bajado de {nombre}", lectura))
    return f"{len(archivos)} archivo(s) cargado(s)"
