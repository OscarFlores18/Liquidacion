"""Corre los bots en segundo plano, uno por vez, y carga lo que bajan."""

from __future__ import annotations

import threading
from datetime import datetime

from . import almacen, credenciales
from .bots import agip, arba, arca, arca_iva, xubio
from .bots.comun import Cancelado, Pedido, correr, explicar
from .lectores import CLASES, ArchivoInvalido, Lectura, NoHaceFalta, leer, verificar

SITIOS = {"xubio": ("Xubio", xubio), "agip": ("AGIP", agip), "arba": ("ARBA", arba), "arca": ("ARCA", arca)}
SOLO_SALDOS = "sifere"  # La misma cuenta de ARCA, pero solo los saldos a favor del mes anterior.
SITIOS[SOLO_SALDOS] = ("SIFERE", arca)
IVA_ARCA = "arca_iva"  # También con la cuenta de ARCA: el saldo de IVA del mes anterior, para la proyección.
SITIOS[IVA_ARCA] = ("ARCA, saldo de IVA", arca_iva)

_candado = threading.Lock()
_cancelar = threading.Event()
_capturas: dict[str, bytes] = {}  # Solo en memoria: la pantalla puede mostrar datos del cliente.
_estado: dict = {"activa": False, "liquidacion": None, "sitios": [], "registro": []}


def estado() -> dict:
    with _candado:
        return {**_estado, "sitios": [dict(s) for s in _estado["sitios"]], "registro": list(_estado["registro"][-200:])}


def captura(sitio: str) -> bytes | None:
    return _capturas.get(sitio)


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["registro"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto})


def _marcar(sitio: str, situacion: str, detalle: str = "", problemas: list[str] | None = None) -> None:
    with _candado:
        for s in _estado["sitios"]:
            if s["clave"] == sitio:
                s.update(estado=situacion, detalle=detalle, problemas=problemas or [], captura=sitio in _capturas)
                if situacion == "procesando":
                    # Lo cargado antes de esta hora no vino de esta corrida.
                    s["desde"] = datetime.now().isoformat(timespec="seconds")


def _cuenta_de(sitio: str) -> str:
    return "arca" if sitio in (SOLO_SALDOS, IVA_ARCA) else sitio


def _cuenta(sitio: str, cliente_id: str) -> tuple[str, str] | None:
    sitio = _cuenta_de(sitio)
    return credenciales.leer(sitio, None if sitio == credenciales.XUBIO else cliente_id)


def iniciar(liquidacion_id: str, sitios: list[str]) -> None:
    liq = almacen.liquidacion(liquidacion_id)
    cliente = almacen.cliente(liq["cliente_id"])
    sitios = [s for s in SITIOS if s in sitios]
    if not sitios:
        raise ValueError("Elegí al menos un sitio.")
    faltan = [SITIOS[_cuenta_de(s)][0] for s in sitios if not _cuenta(s, cliente["id"])]
    if faltan:
        raise ValueError(f"Falta cargar la clave de {', '.join(faltan)} en Clientes.")
    with _candado:
        if _estado["activa"]:
            raise ValueError("Ya hay una descarga en curso: esperá a que termine o cancelala.")
        _cancelar.clear()
        # Al reintentar un sitio queda a la vista cómo terminaron los otros.
        otros = {s["clave"]: s for s in _estado["sitios"] if s["clave"] not in sitios} if _estado["liquidacion"] == liquidacion_id else {}
        for s in list(_capturas):
            if s not in otros:
                del _capturas[s]
        nuevos = {s: {"clave": s, "nombre": SITIOS[s][0], "estado": "pendiente", "detalle": "", "problemas": [], "captura": False, "desde": ""} for s in sitios}
        _estado.update(activa=True, liquidacion=liquidacion_id, registro=[], sitios=[{**otros, **nuevos}[s] for s in SITIOS if s in otros or s in nuevos])
    threading.Thread(target=_correr, args=(liq, cliente, sitios), daemon=True).start()


def _correr(liq: dict, cliente: dict, sitios: list[str]) -> None:
    try:
        for sitio in sitios:
            if _cancelar.is_set():
                _marcar(sitio, "cancelado")
                continue
            _marcar(sitio, "procesando")
            _un_sitio(sitio, liq, cliente)
    finally:
        with _candado:
            _estado["activa"] = False


def _un_sitio(sitio: str, liq: dict, cliente: dict) -> None:
    """Corre un bot y carga todo lo que haya llegado a bajar, aunque después haya fallado."""
    nombre, bot = SITIOS[sitio]
    cuenta = _cuenta(sitio, cliente["id"])
    if not cuenta:
        return _marcar(sitio, "error", f"Falta la clave de {SITIOS[_cuenta_de(sitio)][0]} en Clientes.")
    es_proyeccion = liq["id"].startswith("proy_")
    pedido = Pedido(cliente=cliente["nombre"], cuit=cliente["cuit"], periodo=liq["periodo"], usuario=cuenta[0], clave=cuenta[1],
                    jurisdicciones=[int(j["codigo"]) for j in liq["jurisdicciones"]], sirtac=bool(liq.get("sirtac")), iva=liq.get("categoria") != "mono",
                    avisar=lambda t: _anotar(f"{nombre}: {t}"), cancelar=_cancelar,
                    por_provincia=not es_proyeccion, visible=es_proyeccion)  # La proyección es la única que se hace con Chrome a la vista.
    cancelado = False
    try:
        correr(pedido, lambda: (bot.bajar_saldos if sitio == SOLO_SALDOS else bot.bajar)(pedido))
    except Cancelado:
        cancelado = True
    except Exception as e:
        pedido.problemas.append(explicar(e, pedido.ultimo_paso))
    if pedido.captura:
        _capturas[sitio] = pedido.captura
    try:
        cargadas = _cargar(liq, pedido)
    except Exception as e:
        cargadas = []
        pedido.problemas.append(str(e.args[0]) if isinstance(e, almacen.NoExiste) else f"No se pudo guardar lo bajado ({type(e).__name__}).")
    detalle = f"Cargado: {', '.join(cargadas)}." if cargadas else ""
    if cancelado:
        _marcar(sitio, "cancelado", detalle)
    elif pedido.problemas:
        _marcar(sitio, "parcial" if cargadas else "error", detalle, pedido.problemas)
    else:
        _marcar(sitio, "ok", detalle or "Sin movimientos en el mes")


def _cargar(liq: dict, pedido: Pedido) -> list[str]:
    """Lee cada archivo por separado: uno que venga mal no arrastra a los demás."""
    carpeta = almacen.DATOS / "descargas" / liq["id"]
    grupos: list[tuple[str, bytes, Lectura]] = []
    for archivo, datos in pedido.bajados:
        seguro = "".join(c for c in archivo if c.isalnum() or c in "._- ").strip()
        carpeta.mkdir(parents=True, exist_ok=True)
        (carpeta / seguro).write_bytes(datos)
        try:
            lectura = leer(archivo, datos)
            verificar(lectura, pedido.cuit, pedido.periodo)
        except NoHaceFalta:
            continue
        except ArchivoInvalido as e:
            # Lo que vino mal no pisa lo que ya estaba cargado.
            pedido.problemas.append(f"«{archivo}» vino mal: {e.args[0]}")
            continue
        igual = next((g for g in grupos if g[2].clases & lectura.clases), None)
        if igual:
            igual[2].sumar(lectura)
        else:
            grupos.append((archivo, datos, lectura))
    leidas = {c for g in grupos for c in g[2].clases}
    vacias = pedido.sin_datos - leidas
    if not leidas and not vacias and not pedido.ddjj and not pedido.padron and not pedido.saldos_iva and not pedido.iva_arca:
        return []
    with almacen.candado:
        # Se vuelve a leer: la persona pudo cargar saldos mientras el bot trabajaba.
        actual = almacen.liquidacion(liq["id"])
        for archivo, datos, lectura in grupos:
            almacen.incorporar(actual, archivo, lectura, almacen.guardar_original(actual, archivo, datos))
        for clase in sorted(vacias):
            antes = next((a["cantidad"] for a in actual["archivos"] if a["clase"] == clase), 0)
            if antes:
                # Un «no hay datos» puede ser un mal momento del sitio: no borra lo que ya estaba.
                vacias.discard(clase)
                pedido.problemas.append(f"El sitio dice que no hay {CLASES[clase]}, pero ya había {antes} registros cargados: se dejaron. Revisalo.")
                continue
            almacen.incorporar(actual, "El bot consultó y no había", Lectura(clases={clase}))
        saldos, dudas = almacen.aplicar_ddjj(actual, pedido.ddjj) if pedido.ddjj else ([], [])
        if pedido.saldos_iva:
            saldos = saldos + almacen.aplicar_saldos_iva(actual, *pedido.saldos_iva)
        if pedido.iva_arca:
            saldos = saldos + almacen.aplicar_iva_arca(actual, pedido.iva_arca)
        nuevas, otras = almacen.aplicar_padron(actual, pedido.padron) if pedido.padron else ([], [])
        pedido.problemas += dudas + otras
        almacen.guardar_liquidacion(actual)
    return nuevas + saldos + [CLASES[c] for c in CLASES if c in leidas] + [f"{CLASES[c]} (sin movimientos)" for c in CLASES if c in vacias]
