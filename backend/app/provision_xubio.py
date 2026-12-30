"""Los bots de Xubio de la provisión de IIBB, en segundo plano y de a una tarea por vez:

- «bajar»: el Libro IVA Ventas del mes de cada cliente elegido y, de paso, su plan de cuentas (solo consulta);
- «cuentas»: solo el plan de cuentas de la empresa de cada uno, para elegir las del asiento (solo consulta);
- «probar»: llena el asiento de cada uno y no lo guarda;
- «subir»: llena el asiento y lo guarda. Si el del mes ya está en Xubio, frena con ese cliente y avisa.

Las fotos de cómo quedó cada asiento quedan solo en memoria: muestran datos del cliente.
"""

from __future__ import annotations

import threading
from datetime import datetime

from . import almacen, credenciales, provision
from .bots import xubio_asiento
from .bots.comun import Cancelado, Pedido, correr, explicar
from .lectores import ArchivoInvalido, leer

TAREAS = {"bajar": "Bajando ventas de Xubio", "cuentas": "Trayendo las cuentas de Xubio", "probar": "Probando el asiento en Xubio", "subir": "Subiendo el asiento a Xubio"}

_candado = threading.Lock()
_cancelar = threading.Event()
_fotos: dict[str, bytes] = {}
_estado: dict = {"activa": False, "tarea": "", "periodo": None, "clientes": [], "registro": []}


def estado() -> dict:
    with _candado:
        return {**_estado, "clientes": [dict(c) for c in _estado["clientes"]], "registro": list(_estado["registro"][-100:])}


def foto(id_: str) -> bytes | None:
    return _fotos.get(id_)


def cancelar() -> None:
    _cancelar.set()


def _anotar(texto: str) -> None:
    with _candado:
        _estado["registro"].append({"hora": datetime.now().strftime("%H:%M:%S"), "texto": texto})


def _marcar(id_: str, **datos) -> None:
    with _candado:
        for c in _estado["clientes"]:
            if c["id"] == id_:
                c.update(datos)


def iniciar(tarea: str, periodo: str, ids: list[str]) -> None:
    if tarea not in TAREAS:
        raise ValueError("No se sabe qué hacer.")
    if tarea in ("bajar", "cuentas"):
        lista = [{"id": c["id"], "nombre": c["nombre"], "cuit": c["cuit"]} for c in almacen.clientes() if c["id"] in ids]
        filas = [{"id": c["id"], "cliente": c["nombre"], "importe": 0.0} for c in lista]
    else:
        lista = [b for b in provision.elegidos(periodo, ids) if b["anticipo"] > 0]
        filas = [{"id": b["id"], "cliente": b["cliente"], "importe": b["anticipo"]} for b in lista]
    if not lista:
        raise ValueError("Elegí al menos un cliente." if tarea in ("bajar", "cuentas") else "Elegí al menos un cliente con las ventas bajadas y anticipo en el mes.")
    cuenta = credenciales.leer(credenciales.XUBIO)
    if not cuenta:
        raise ValueError("Falta cargar la clave de Xubio en Clientes.")
    with _candado:
        if _estado["activa"]:
            raise ValueError("Ya hay un bot de Xubio trabajando en la provisión: esperá a que termine.")
        _cancelar.clear()
        _fotos.clear()
        _estado.update(activa=True, tarea=tarea, periodo=periodo, registro=[], clientes=[
            {**f, "estado": "pendiente", "detalle": "", "ya": None, "foto": False} for f in filas])
    primero = filas[0]
    pedido = Pedido(cliente=primero["cliente"], cuit="", periodo=periodo, usuario=cuenta[0], clave=cuenta[1], avisar=_anotar, cancelar=_cancelar)
    threading.Thread(target=_correr, args=(tarea, pedido, lista), daemon=True).start()


def _correr(tarea: str, pedido: Pedido, lista: list[dict]) -> None:
    def asiento(id_: str, situacion: str, detalle: str, ya: str | None, imagen: bytes | None) -> None:
        if imagen:
            _fotos[id_] = imagen
        if tarea == "subir" and situacion in ("ok", "ya") and ya:
            provision.anotar(pedido.periodo, id_, asiento=ya)
        _marcar(id_, estado=situacion, detalle=detalle, ya=ya, foto=bool(imagen))

    def ventas(id_: str, nombre: str, datos: bytes | None, error: str, provincias: tuple[str, bytes] | None = None, sin_provincias: str = "") -> None:
        if error:
            provision.anotar(pedido.periodo, id_, error=error)
            return _marcar(id_, estado="error", detalle=error)
        try:
            lectura = leer(nombre, datos) if datos else None
            if lectura is not None and "ventas" not in lectura.clases:
                raise ArchivoInvalido("Xubio no devolvió el Libro IVA Ventas.")
        except ArchivoInvalido as e:
            provision.anotar(pedido.periodo, id_, error=str(e))
            return _marcar(id_, estado="error", detalle=str(e))
        comprobantes = lectura.ventas if lectura else []
        if datos:
            provision.guardar_original(pedido.periodo, id_, datos)
        extra = {"provincias": None, "sin_provincias": sin_provincias}  # Las de una bajada anterior no sirven para estas ventas.
        if provincias:
            try:
                extra["provincias"] = leer(*provincias).provincias
            except ArchivoInvalido:
                pass  # Queda sin las provincias y la pantalla lo avisa.
        provision.anotar(pedido.periodo, id_, ventas=comprobantes, archivo=nombre, error="", **extra)
        _marcar(id_, estado="ok", detalle=f"{len(comprobantes)} comprobantes de venta." if comprobantes else "No hubo ventas en el mes.")

    def traer_cuentas(id_: str, lista_: list[dict], error: str = "") -> None:
        if lista_:
            provision.guardar_cuentas(id_, lista_)
        if tarea == "cuentas":
            if error:
                provision.guardar_cuentas(id_, error=error)
            _marcar(id_, estado="error" if error else "ok", detalle=error or f"{len(lista_)} cuentas en Xubio.")

    nombres = {(x.get("cliente") or x.get("nombre")): x["id"] for x in lista}
    original = pedido.paso

    def paso(texto: str) -> None:
        for nombre, id_ in nombres.items():
            # El que ya terminó no vuelve atrás: después de las ventas, el bot trae sus cuentas.
            if (texto.startswith(nombre) or texto.endswith(nombre)) and any(c["id"] == id_ and c["estado"] == "pendiente" for c in _estado["clientes"]):
                _marcar(id_, estado="procesando")
        original(texto)

    pedido.paso = paso
    motivo = ""
    try:
        if tarea == "bajar":
            correr(pedido, lambda: xubio_asiento.bajar_ventas(pedido, lista, ventas, traer_cuentas))
        elif tarea == "cuentas":
            correr(pedido, lambda: xubio_asiento.bajar_cuentas(pedido, lista, traer_cuentas))
        else:
            for b in lista:
                b["debe"], b["haber"] = b["cuentas"]["debe"], b["cuentas"]["haber"]
            correr(pedido, lambda: xubio_asiento.subir(pedido, lista, tarea == "subir", asiento))
    except Cancelado:
        motivo = "Se canceló."
    except Exception as e:  # noqa: BLE001 - el motivo va a los clientes que no llegaron
        motivo = explicar(e, pedido.ultimo_paso)
    finally:
        with _candado:
            for c in _estado["clientes"]:
                if c["estado"] in ("pendiente", "procesando"):
                    c.update(estado="error", detalle=motivo or "No se llegó a hacer.")
            _estado["activa"] = False
