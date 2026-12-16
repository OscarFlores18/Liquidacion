"""Clientes y liquidaciones en archivos JSON, dentro de `backend/datos/`.

Una liquidación es un cliente y un mes: su id es «<cliente>_<AAAA-MM>».
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

from . import calculo

DATOS = Path(os.environ.get("LIQUIDACION_DATOS") or Path(__file__).resolve().parents[1] / "datos")
# Los bots escriben desde otro hilo: leer, cambiar y guardar va siempre con el candado.
candado = threading.RLock()


class NoExiste(KeyError):
    pass


def _leer(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defecto


def _escribir(ruta: Path, datos) -> None:
    """Primero a un temporal: si se corta la luz, queda el archivo anterior entero."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    temporal.replace(ruta)


# --- Clientes ------------------------------------------------------------------------


def clientes() -> list[dict]:
    return sorted(_leer(DATOS / "clientes.json", []), key=lambda c: c["nombre"].casefold())


def cliente(id_: str) -> dict:
    encontrado = next((c for c in clientes() if c["id"] == id_), None)
    if not encontrado:
        raise NoExiste("El cliente no existe.")
    return encontrado


def guardar_cliente(datos: dict, id_: str | None = None) -> dict:
    with candado:
        lista = clientes()
        if any(c["cuit"] == datos["cuit"] and c["id"] != id_ for c in lista):
            raise ValueError("Ya hay un cliente con ese CUIT.")
        if id_ and not any(c["id"] == id_ for c in lista):
            raise NoExiste("El cliente no existe.")
        nuevo = {**datos, "id": id_ or uuid.uuid4().hex[:10]}
        _escribir(DATOS / "clientes.json", [c for c in lista if c["id"] != nuevo["id"]] + [nuevo])
        return nuevo


def borrar_cliente(id_: str) -> None:
    with candado:
        cliente(id_)
        if any(r["cliente_id"] == id_ for r in liquidaciones()):
            raise ValueError("El cliente tiene liquidaciones: borralas primero.")
        _escribir(DATOS / "clientes.json", [c for c in clientes() if c["id"] != id_])


# --- Liquidaciones ---------------------------------------------------------------------


def _ruta(id_: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}_\d{4}-\d{2}", id_):
        raise NoExiste("La liquidación no existe.")
    return DATOS / "liquidaciones" / f"{id_}.json"


def liquidacion(id_: str) -> dict:
    datos = _leer(_ruta(id_), None)
    if datos is None:
        raise NoExiste("La liquidación no existe.")
    return datos


def guardar_liquidacion(liq: dict) -> dict:
    liq["modificada"] = datetime.now().isoformat(timespec="seconds")
    _escribir(_ruta(liq["id"]), liq)
    return liq


def borrar_liquidacion(id_: str) -> None:
    with candado:
        liquidacion(id_)
        _ruta(id_).unlink()


def mes_anterior(periodo: str) -> str:
    anio, mes = map(int, periodo.split("-"))
    return f"{anio - 1}-12" if mes == 1 else f"{anio}-{mes - 1:02d}"


def saldos_del_mes_anterior(cliente_id: str, periodo: str) -> dict | None:
    """Con qué saldos a favor cerró el mes anterior, si se liquidó acá."""
    try:
        previa = liquidacion(f"{cliente_id}_{mes_anterior(periodo)}")
    except NoExiste:
        return None
    r = calculo.calcular(previa)
    return {
        "iibb": {str(f["codigo"]): float(f["a_favor"]) for f in r["iibb"]["filas"]},
        "saldo_tecnico": float(r["iva"]["saldo_tecnico"]), "saldo_libre": float(r["iva"]["saldo_libre"]),
    }


def crear_liquidacion(cliente_id: str, periodo: str) -> dict:
    """Arranca con los coeficientes del cliente y los saldos con que cerró el mes anterior."""
    with candado:
        datos = cliente(cliente_id)
        id_ = f"{cliente_id}_{periodo}"
        if _ruta(id_).exists():
            raise ValueError("Ese mes ya está creado para el cliente.")
        previos = saldos_del_mes_anterior(cliente_id, periodo) or {"iibb": {}, "saldo_tecnico": 0.0, "saldo_libre": 0.0}
        return guardar_liquidacion({
            "id": id_, "cliente_id": cliente_id, "cliente": datos["nombre"], "cuit": datos["cuit"],
            "categoria": datos.get("categoria", "ri"), "periodo": periodo, "vencimiento": None, "fecha_pago": None,
            "jurisdicciones": [{**j, "ajuste_base": 0.0, "saldo_anterior": previos["iibb"].get(str(j["codigo"]), 0.0)}
                               for j in datos["jurisdicciones"]],
            "transporte": {"base": 0.0, "alicuota": 2.0},
            "iva": {"ajuste_cf": 0.0, "saldo_tecnico": previos["saldo_tecnico"],
                    "saldo_libre": previos["saldo_libre"], "compensaciones": 0.0},
            "comprobantes": {"ventas": [], "compras": []}, "movimientos": [], "archivos": [], "avisos": [],
            "creada": datetime.now().isoformat(timespec="seconds"),
        })


def liquidaciones() -> list[dict]:
    """Resumen de todas, de la más nueva a la más vieja."""
    salida = []
    for ruta in (DATOS / "liquidaciones").glob("*.json"):
        liq = _leer(ruta, None)
        if not liq:
            continue
        r = calculo.calcular(liq)
        salida.append({
            **{k: liq[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo", "vencimiento", "modificada")},
            "base": r["base"], "iibb_a_pagar": r["iibb"]["total"]["a_pagar"],
            "iibb_a_favor": r["iibb"]["total"]["a_favor"], "iva_a_pagar": r["iva"]["a_pagar"],
            "iva_a_favor": r["iva"]["saldo_tecnico"] + r["iva"]["saldo_libre"],
            "pendientes": sum(c["nivel"] != "ok" for c in r["controles"]),
        })
    return sorted(salida, key=lambda x: (x["periodo"], x["modificada"]), reverse=True)


def incorporar(liq: dict, nombre: str, lectura) -> dict:
    """Suma lo leído de un archivo. Cada clase reemplaza a la misma clase anterior."""
    for libro in ("ventas", "compras"):
        if libro in lectura.clases:
            liq["comprobantes"][libro] = getattr(lectura, libro)
    liq["movimientos"] = [m for m in liq["movimientos"] if m["clase"] not in lectura.clases] + lectura.movimientos
    ahora = datetime.now().isoformat(timespec="seconds")
    liq["archivos"] = [a for a in liq["archivos"] if a["clase"] not in lectura.clases]
    for clase in sorted(lectura.clases):
        cantidad = len(getattr(lectura, clase)) if clase in ("ventas", "compras") else sum(m["clase"] == clase for m in lectura.movimientos)
        liq["archivos"].append({"clase": clase, "nombre": nombre, "cantidad": cantidad, "cargado": ahora})
    liq["avisos"] = [a for a in liq["avisos"] if a["archivo"] != nombre] + [{"archivo": nombre, "texto": t} for t in lectura.avisos]
    return liq


def quitar(liq: dict, clase: str) -> dict:
    if clase in ("ventas", "compras"):
        liq["comprobantes"][clase] = []
    liq["movimientos"] = [m for m in liq["movimientos"] if m["clase"] != clase]
    liq["archivos"] = [a for a in liq["archivos"] if a["clase"] != clase]
    nombres = {a["nombre"] for a in liq["archivos"]}
    liq["avisos"] = [a for a in liq["avisos"] if a["archivo"] in nombres]
    return liq


def aplicar_papel(liq: dict, papel: dict) -> dict:
    for campo in ("jurisdicciones", "transporte", "iva", "vencimiento"):
        liq[campo] = papel[campo]
    return liq


def fecha_valida(texto: str | None) -> bool:
    try:
        return texto is None or bool(date.fromisoformat(texto))
    except ValueError:
        return False
