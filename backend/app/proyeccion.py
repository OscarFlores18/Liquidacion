"""Cuánto IVA va a pagar el cliente, con lo que hay en Xubio hasta un día del mes.

Es la «Posición IVA» de Xubio con la cuenta de la liquidación: las retenciones y
percepciones sufridas y los saldos a favor del mes anterior siempre descuentan.
Se guarda aparte: ni crea ni toca la liquidación del mes.
"""

from __future__ import annotations

import calendar
import copy
from datetime import date
from decimal import Decimal

from openpyxl import Workbook

from . import almacen, borrador, calculo, credenciales, descargas
from .periodos import mes_anterior

IVA_ARCA = ("arca", "arca_sire")
DE_XUBIO = ("ventas", "compras", "xubio_retper")
PARRAFOS = {1: "Primer párrafo · saldo técnico", 2: "Segundo párrafo · libre disponibilidad"}
_NO_LIQUIDA = "El cliente es monotributista: no liquida IVA."


def abrir(cliente_id: str, periodo: str) -> dict:
    """La proyección de ese cliente y ese mes; si no hay, la empieza con lo de Xubio que ya tenga la liquidación."""
    id_ = f"proy_{cliente_id}_{periodo}"
    with almacen.candado:
        cliente = almacen.cliente(cliente_id)
        if cliente.get("categoria") == "mono":
            raise ValueError(_NO_LIQUIDA)
        try:
            return almacen.liquidacion(id_)
        except almacen.NoExiste:
            pass
        if periodo > date.today().isoformat()[:7]:
            raise ValueError("Ese mes todavía no empezó.")
        p = almacen.nueva(id_, cliente, periodo, almacen.saldos_del_mes_anterior(cliente_id, periodo))
        try:
            liq = copy.deepcopy(almacen.liquidacion(f"{cliente_id}_{periodo}"))
        except almacen.NoExiste:
            liq = None
        if liq:
            p["comprobantes"] = {k: liq["comprobantes"][k] for k in ("ventas", "compras")}
            p["movimientos"] = [m for m in liq["movimientos"] if m["clase"] in DE_XUBIO]
            p["archivos"] = [{**a, "original": None} for a in liq["archivos"] if a["clase"] in DE_XUBIO]
            p["iva"] = liq["iva"]
            if liq.get("iva_xubio"):
                p["iva_xubio"] = liq["iva_xubio"]
                p["iva"].update({k: liq["iva_xubio"][k] for k in ("saldo_tecnico", "saldo_libre")})
            nombres = {a["nombre"] for a in p["archivos"]}
            p["avisos"] = [a for a in liq["avisos"] if a["archivo"] in nombres]
        return almacen.guardar_liquidacion(p)


def proyeccion(id_: str) -> dict:
    if not id_.startswith("proy_"):
        raise almacen.NoExiste("La proyección no existe.")
    return almacen.liquidacion(id_)


def cambiar(id_: str, datos: dict) -> dict:
    """El día y los saldos anteriores que escribió la persona."""
    with almacen.candado:
        p = proyeccion(id_)
        if datos.get("hasta"):
            p["hasta"] = _fecha(p, datos["hasta"])
        saldos = {k: datos[k] for k in ("saldo_tecnico", "saldo_libre") if datos.get(k) is not None}
        if saldos:
            p["iva"].update(saldos)
            p["saldos_a_mano"] = True
        return almacen.guardar_liquidacion(p)


def traer(id_: str) -> None:
    """Solo Xubio y, si se puede entrar, los saldos anteriores de SIFERE. Nada de ARCA, AGIP ni ARBA."""
    p = proyeccion(id_)
    descargas.iniciar(id_, ["xubio"] + (["sifere"] if p["jurisdicciones"] and _entra_a_sifere(p) else []))


def _entra_a_sifere(p: dict) -> bool:
    return bool(credenciales.leer("arca", p["cliente_id"]))  # a SIFERE se entra con la clave de ARCA


def ver(p: dict) -> dict:
    """Lo que muestra la pantalla."""
    r = calcular(p)
    return {**{k: p[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo")}, **{k: p["iva"][k] for k in ("saldo_tecnico", "saldo_libre")},
            "sifere": _de_sifere(p), "sin_sifere": bool(p["jurisdicciones"]) and not _entra_a_sifere(p), **r,
            "avisos": [a["texto"].removeprefix("Xubio: ") for a in p["avisos"]],
            "hoja": borrador.pintar([_hoja(p, r)])[0]}


def _de_sifere(p: dict) -> list[dict]:
    """El saldo a favor de IIBB con que cerró el mes anterior cada jurisdicción."""
    anterior = (p.get("sifere") or {}).get("anterior", {})
    return [{"nombre": calculo.nombre_jurisdiccion(int(c)), "importe": v} for c, v in sorted(anterior.items()) if v > 0]


def lista() -> list[dict]:
    """Las que tienen datos, para el historial."""
    salida = []
    for p in almacen.proyecciones():
        if not p["archivos"]:
            continue
        r = calcular(p)
        salida.append({**{k: p[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo")}, "hasta": r["hasta"], "a_pagar": r["iva"]["a_pagar"], "a_favor": r["a_favor"]})
    return salida


def _dia(iso: str) -> str:
    return f"{iso[8:]}/{iso[5:7]}/{iso[:4]}"


def _mes(periodo: str) -> str:
    return f"{periodo[5:]}/{periodo[:4]}"


def fin_de_mes(periodo: str) -> str:
    anio, mes = map(int, periodo.split("-"))
    return f"{periodo}-{calendar.monthrange(anio, mes)[1]:02d}"


def _tope(periodo: str) -> str:
    """El último día que se puede elegir: de mañana en adelante todavía no hay nada registrado."""
    return min(fin_de_mes(periodo), date.today().isoformat())


def _bajado(liq: dict) -> str | None:
    """Cuándo se bajaron los libros. Lo que se cargó en Xubio después no está."""
    dias = [a["cargado"] for a in liq["archivos"] if a["clase"] in ("ventas", "compras")]
    return min(dias) if dias else None


def _fecha(liq: dict, hasta: str | None) -> str:
    """El día pedido; si no se dice, el día en que se trajeron los datos, o el último del mes si ya había cerrado."""
    periodo = liq["periodo"]
    if hasta is None:
        dia = (_bajado(liq) or date.today().isoformat())[:10]
        return dia if dia.startswith(periodo) else fin_de_mes(periodo)
    if not almacen.fecha_valida(hasta) or not hasta.startswith(periodo + "-"):
        raise ValueError(f"La fecha tiene que ser un día de {_mes(periodo)}.")
    if hasta > _tope(periodo):
        raise ValueError(f"No se puede proyectar después de hoy, {_dia(_tope(periodo))}: todavía no hay datos.")
    return hasta


def _movimientos(liq: dict, hasta: str) -> tuple[list[dict], str]:
    """Retenciones y percepciones de IVA. Manda ARCA, como en la liquidación; si no se bajó, lo que está en Xubio."""
    cargadas = {a["clase"] for a in liq["archivos"]} | {m["clase"] for m in liq["movimientos"]}
    fuente = "ARCA" if cargadas & set(IVA_ARCA) else "Xubio" if "xubio_retper" in cargadas else ""
    origen = "organismo" if fuente == "ARCA" else "xubio"
    suyos = [m for m in liq["movimientos"] if m["impuesto"] == "IVA" and m["origen"] == origen and (m["fecha"] or "") <= hasta]
    return suyos, fuente


def _saldos(liq: dict) -> list[dict]:
    """Los saldos a favor del mes anterior que se conocen: el de la liquidación hecha acá y el de Xubio."""
    propio, xubio = _previo(liq), liq.get("iva_xubio")
    return ([{"origen": "liquidacion", **propio}] if propio else []) + (
        [{"origen": "xubio", "periodo": mes_anterior(liq["periodo"]), "completo": True, **{k: xubio[k] for k in ("saldo_tecnico", "saldo_libre")}}] if xubio else [])


def _previo(liq: dict) -> dict | None:
    """Con qué saldos cerró el mes anterior, si se liquidó acá, y si ese mes está completo."""
    periodo = mes_anterior(liq["periodo"])
    try:
        anterior = almacen.liquidacion(f"{liq['cliente_id']}_{periodo}")
    except almacen.NoExiste:
        return None
    r = calculo.calcular(anterior)
    return {"periodo": periodo, "saldo_tecnico": r["iva"]["saldo_tecnico"], "saldo_libre": r["iva"]["saldo_libre"],
            "completo": not {"ventas", "compras", "arca"} & set(r["faltan"])}


def calcular(liq: dict, hasta: str | None = None) -> dict:
    if calculo.es_monotributista(liq):
        raise ValueError(_NO_LIQUIDA)
    guardada = liq.get("hasta")
    hasta = _fecha(liq, hasta or (min(guardada, _tope(liq["periodo"])) if guardada else None))
    libros = {k: [c for c in liq["comprobantes"][k] if c["fecha"] <= hasta] for k in ("ventas", "compras")}
    movimientos, fuente = _movimientos(liq, hasta)
    # Pasan como del organismo: la cuenta es la misma que la de la liquidación.
    creditos: dict[tuple, Decimal] = {}
    for m in movimientos:
        clave = ("IVA", m["tipo"])
        creditos[clave] = creditos.get(clave, calculo.CERO) + calculo.dec(m["importe"])
    iva = calculo.posicion_iva(liq, libros["ventas"], libros["compras"], creditos)

    a_favor = iva["saldo_tecnico"] + iva["saldo_libre"]
    # Todo en positivo: el signo dice si suma o resta, y el último renglón, si paga o le queda a favor.
    renglones = [
        ("IVA Débito Fiscal", iva["debito"], "", ""),
        ("IVA Crédito Fiscal", iva["credito"], "−", ""),
        ("Saldo técnico a favor del período anterior", iva["tecnico_anterior"], "−", ""),
        ("Saldo técnico a favor del contribuyente", iva["saldo_tecnico"], "", "subtotal") if iva["saldo_tecnico"]
        else ("Saldo técnico a favor de ARCA", max(-iva["primer_parrafo"], calculo.CERO), "", "subtotal"),
        ("Retenciones de IVA sufridas", iva["retenciones"], "−", ""),
        ("Percepciones de IVA sufridas", iva["percepciones"], "−", ""),
        ("Saldo de libre disponibilidad del período anterior", iva["libre_anterior"], "−", ""),
        *([("Compensaciones", iva["compensaciones"], "−", "")] if iva["compensaciones"] else []),
        ("Saldo de libre disponibilidad a favor del contribuyente", iva["saldo_libre"], "", "subtotal"),
        ("IVA a favor", a_favor, "", "favor") if a_favor and not iva["a_pagar"] else ("IVA a pagar", iva["a_pagar"], "", "total"),
    ]
    clases = {a["clase"]: a for a in liq["archivos"]}
    faltan = [calculo.TITULOS[c] for c in ("ventas", "compras") if c not in clases and not liq["comprobantes"][c]]
    if not fuente:
        faltan.append("las retenciones y percepciones de IVA")
    al = _bajado(liq)
    return {
        "hasta": hasta, "desde": f"{liq['periodo']}-01", "fin": fin_de_mes(liq["periodo"]), "tope": _tope(liq["periodo"]), "iva": iva, "a_favor": a_favor,
        "renglones": [{"nombre": n, "importe": i + 0, "signo": s, "clase": c, "parrafo": 0 if k == len(renglones) - 1 else 1 if k < 4 else 2}
                      for k, (n, i, s, c) in enumerate(renglones)],
        "cantidad": {k: len(v) for k, v in libros.items()}, "fuente": fuente, "faltan": faltan,
        "cargado": al, "vieja": bool(al and al[:10] < hasta), "saldos": _saldos(liq),
    }


def _hoja(liq: dict, p: dict) -> borrador.Hoja:
    """La hoja para mandarle al cliente: la misma que se ve en la vista previa y que baja en Excel."""
    h = borrador.Hoja("Proyección IVA", [17, 15, 36, 23])
    h.grilla = False
    h.poner("B1", "Proyección de IVA", "ytitulo", hasta="D3")
    c = liq["cuit"]
    for f, (rotulo, dato) in enumerate((("Cliente", liq["cliente"]), ("CUIT", f"{c[:2]}-{c[2:10]}-{c[10:]}"), ("Período", _mes(liq["periodo"])),
                                        ("Datos hasta el", _dia(p["hasta"]))), start=5):
        h.poner(f"A{f}", rotulo, "yrotulo")
        h.poner(f"B{f}", dato, "ydato", hasta=f"D{f}", texto=True)
    f, parrafo = 10, None
    for r in p["renglones"]:
        if r["parrafo"] != parrafo:
            parrafo = r["parrafo"]
            f += f > 10
            if parrafo:
                h.poner(f"A{f}", PARRAFOS[parrafo], "yseccion", hasta=f"D{f}")
                f += 1
        estilo = {"": "yfila", "subtotal": "ysub", "total": "ytotal", "favor": "yfavor"}[r["clase"]]
        h.poner(f"A{f}", f"{r['signo']} {r['nombre']}".strip(), estilo, hasta=f"C{f}")
        h.poner(f"D{f}", float(r["importe"]), estilo, "dos")
        if not parrafo:
            h.altos[f] = 30
        f += 1
    h.poner(f"A{f + 1}", "Es una estimación con lo registrado hasta esa fecha. Puede cambiar al cerrar el mes.", "ynota", hasta=f"D{f + 1}")
    if p["faltan"]:
        h.poner(f"A{f + 2}", f"Todavía falta: {', '.join(p['faltan'])}.", "yfalta", hasta=f"D{f + 2}")
    return h


def excel(liq: dict, hasta: str | None = None) -> bytes:
    """Va con los importes escritos y no con fórmulas: así se ven también desde el teléfono."""
    libro = Workbook()
    libro.remove(libro.active)
    borrador.escribir(libro, _hoja(liq, calcular(liq, hasta))).page_setup.orientation = "portrait"
    return borrador.guardar(libro)
