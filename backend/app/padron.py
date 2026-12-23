"""El bot que mira en el Padrón Web (SIFERE) si el cliente tiene jurisdicciones que no están cargadas.

Solo consulta. Lo que encuentra queda acá: la pantalla de Clientes lo pone en la ficha para que la persona lo guarde,
y en una liquidación se agrega con `almacen.aplicar_padron`.
"""

from __future__ import annotations

import threading
from datetime import date, datetime

from . import almacen, credenciales, deducciones_sifere, descargas
from .bots import arca
from .bots.comun import Cancelado, Pedido, correr, explicar

_candado = threading.Lock()
_cancelar = threading.Event()
_foto: dict[str, bytes] = {}
_VACIO = {"activa": False, "cliente": "", "periodo": "", "situacion": "", "detalle": "", "paso": "", "foto": False, "cuando": "",
          "padron": {}, "nuevas": [], "otras": []}
_estado: dict = dict(_VACIO)


def estado() -> dict:
    with _candado:
        return {k: v for k, v in _estado.items() if k != "padron"}


def foto() -> bytes | None:
    return _foto.get("ultima")


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["paso"] = texto


def iniciar(cliente_id: str, periodo: str | None = None) -> None:
    cliente = almacen.cliente(cliente_id)
    cuenta = credenciales.leer("arca", cliente_id)
    if not cuenta:
        raise ValueError("Falta cargar la clave de ARCA del cliente en Clientes.")
    if descargas.estado()["activa"] or deducciones_sifere.estado()["activa"]:
        raise ValueError("Hay otro bot trabajando: esperá a que termine.")
    periodo = periodo or date.today().isoformat()[:7]
    with _candado:
        if _estado["activa"]:
            raise ValueError("Ya se están buscando jurisdicciones: esperá a que termine.")
        _cancelar.clear()
        _foto.clear()
        _estado.update(_VACIO | {"activa": True, "cliente": cliente_id, "periodo": periodo, "paso": "Arrancando"})
    pedido = Pedido(cliente=cliente["nombre"], cuit=cliente["cuit"], periodo=periodo, usuario=cuenta[0], clave=cuenta[1], avisar=_anotar, cancelar=_cancelar,
                    visible=True)  # Con Chrome a la vista, para ver por dónde entra.
    threading.Thread(target=_correr, args=(pedido, cliente), daemon=True).start()


def _correr(pedido: Pedido, cliente: dict) -> None:
    situacion, detalle, nuevas, otras = "error", "", [], []
    try:
        correr(pedido, lambda: arca.bajar_padron(pedido))
        if pedido.padron:
            situacion = "ok"
            nuevas, otras = almacen.faltan_del_padron(cliente["jurisdicciones"], pedido.padron, pedido.periodo)
        else:
            detalle = "El padrón de SIFERE no muestra ninguna jurisdicción para este cliente."
    except Cancelado:
        detalle = "Se canceló."
    except Exception as e:  # noqa: BLE001 - el motivo va a la pantalla
        detalle = explicar(e, pedido.ultimo_paso)
    finally:
        if pedido.captura:
            _foto["ultima"] = pedido.captura
        with _candado:
            _estado.update(activa=False, situacion=situacion, detalle=detalle, foto=bool(pedido.captura), padron=pedido.padron, nuevas=nuevas, otras=otras,
                           cuando=datetime.now().isoformat(timespec="seconds"))


def aplicar(liquidacion_id: str) -> dict:
    """Agrega a la liquidación, y a la ficha, las nuevas que encontró la última búsqueda de ese cliente."""
    with almacen.candado:
        liq = almacen.liquidacion(liquidacion_id)
        with _candado:
            if _estado["activa"] or _estado["situacion"] != "ok" or _estado["cliente"] != liq["cliente_id"]:
                raise ValueError("Primero buscá las jurisdicciones de este cliente.")
            encontrado = dict(_estado["padron"])
        almacen.aplicar_padron(liq, encontrado)
        return almacen.guardar_liquidacion(liq)
