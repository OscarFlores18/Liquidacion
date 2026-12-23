"""El bot que lleva los lotes a SIFERE Web, en segundo plano y de a un cliente por vez:

- «probar»: hace todo el recorrido y no importa nada;
- «importar»: importa los lotes en el borrador del mes. No los incluye en la DJ, no la finaliza ni la presenta.

SIFERE deja una sola sesión por CUIT: si ya hay una abierta frena y pregunta; solo la corta si la persona lo confirma.
La foto de cómo quedó va solo en memoria: muestra datos del cliente.
"""

from __future__ import annotations

import threading
from datetime import datetime

from . import almacen, credenciales, deducciones, descargas
from .bots import sifere_ddjj
from .bots.comun import Cancelado, Pedido, correr, explicar

TAREAS = ("probar", "importar")

_candado = threading.Lock()
_cancelar = threading.Event()
_foto: dict[str, bytes] = {}
_estado: dict = {"activa": False, "tarea": "", "periodo": "", "cliente": "", "situacion": "", "detalle": "", "foto": False, "registro": []}


def estado() -> dict:
    with _candado:
        return {**_estado, "registro": list(_estado["registro"][-100:])}


def foto() -> bytes | None:
    return _foto.get("ultima")


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["registro"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto})


def iniciar(tarea: str, periodo: str, cliente_id: str, cortar: bool = False) -> None:
    if tarea not in TAREAS:
        raise ValueError("No se sabe qué hacer.")
    cliente = almacen.cliente(cliente_id)
    situacion = deducciones.cliente_del_mes(cliente, periodo)
    if not situacion["liquidacion"] or situacion["faltan"]:
        raise ValueError("Primero traé las percepciones y retenciones del mes.")
    liq = almacen.liquidacion(situacion["liquidacion"])
    lista = [(lote, *deducciones.archivo(liq, lote), len(filas)) for lote, filas in situacion["lotes"].items() if filas]
    if not lista:
        raise ValueError("No hay percepciones ni retenciones para importar en el mes.")
    cuenta = credenciales.leer("arca", cliente_id)
    if not cuenta:
        raise ValueError("Falta cargar la clave de ARCA del cliente en Clientes.")
    if descargas.estado()["activa"]:
        raise ValueError("Hay una descarga en marcha: esperá a que termine.")
    with _candado:
        if _estado["activa"]:
            raise ValueError("El bot de SIFERE ya está trabajando: esperá a que termine.")
        _cancelar.clear()
        _foto.clear()
        _estado.update(activa=True, tarea=tarea, periodo=periodo, cliente=cliente_id, situacion="", detalle="", foto=False, registro=[])
    pedido = Pedido(cliente=cliente["nombre"], cuit=cliente["cuit"], periodo=periodo, usuario=cuenta[0], clave=cuenta[1],
                    avisar=_anotar, cancelar=_cancelar, visible=tarea == "probar")  # La prueba es para ver el recorrido.
    threading.Thread(target=_correr, args=(tarea, pedido, lista, cortar), daemon=True).start()


def _correr(tarea: str, pedido: Pedido, lista: list, cortar: bool) -> None:
    situacion, detalle, resultado = "error", "", []
    try:
        correr(pedido, lambda: resultado.append(sifere_ddjj.llevar(pedido, lista, tarea == "importar", cortar)))
        situacion, detalle = "ok", resultado[-1]
    except Cancelado:
        detalle = "Se canceló."
    except sifere_ddjj.SesionAbierta as e:
        situacion, detalle = "sesion", str(e)
    except Exception as e:  # noqa: BLE001 - el motivo va a la pantalla
        detalle = explicar(e, pedido.ultimo_paso)
    finally:
        if pedido.captura:
            _foto["ultima"] = pedido.captura
        with _candado:
            _estado.update(activa=False, situacion=situacion, detalle=detalle, foto=bool(pedido.captura))
