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

from . import almacen, borrador, calculo, credenciales, descargas, lectores
from .periodos import mes_anterior

IVA_ARCA = ("arca", "arca_sire")
SALDOS = ("saldo_tecnico", "saldo_libre")
DE_XUBIO = ("ventas", "compras", "xubio_retper")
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
            propios = [liq["iva"][k] for k in SALDOS]
            conocidos = [[float(s[k]) for k in SALDOS] for s in _saldos(liq)]
            if any(propios) and conocidos and propios not in conocidos:
                p["saldos_a_mano"] = True  # Los escribió la persona en la liquidación.
            if liq.get("iva_xubio"):
                p["iva_xubio"] = liq["iva_xubio"]
                if not p.get("saldos_a_mano"):
                    p["iva"].update({k: liq["iva_xubio"][k] for k in SALDOS})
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
        saldos = {k: datos[k] for k in SALDOS if datos.get(k) is not None}
        if saldos:
            # El que no se cambió queda como se veía en la pantalla.
            p["iva"].update({k: float(v) for k, v in _vigentes(p)[0].items()} | saldos)
            p["saldos_a_mano"] = True
        return almacen.guardar_liquidacion(p)


def traer(id_: str) -> None:
    """Xubio y, con la clave de ARCA, el saldo de IVA de la declaración presentada. Nada de SIFERE, AGIP ni ARBA."""
    p = proyeccion(id_)
    descargas.iniciar(id_, ["xubio"] + ([descargas.IVA_ARCA] if _entra_a_arca(p) else []))


def _entra_a_arca(p: dict) -> bool:
    return bool(credenciales.leer("arca", p["cliente_id"]))


def ver(p: dict) -> dict:
    """Lo que muestra la pantalla."""
    r = calcular(p)
    return {**{k: p[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo")}, "saldo_tecnico": r["iva"]["tecnico_anterior"], "saldo_libre": r["iva"]["libre_anterior"],
            "sin_arca": not _entra_a_arca(p), **r,
            **_sin_descontar(p, r["hasta"]),
            "hoja": borrador.pintar([_hoja(p, r)])[0]}


def _sin_descontar(p: dict, hasta: str) -> dict:
    """Lo que trajo Xubio hasta ese día sin decir de qué impuesto es, de mayor a menor, y los demás avisos."""
    avisos = p["avisos"]
    viejos = {a["archivo"] for a in avisos if "dato" not in a and "no se reconoció el concepto" in a["texto"]}
    if viejos:
        # De antes de guardar el proveedor y la factura: se sacan del informe original.
        guardado = almacen.original(p, "xubio_retper")
        try:
            leido = lectores.leer(*guardado) if guardado else None
        except ValueError:
            leido = None
        if leido:
            # Los avisos de los demás archivos quedan como estaban.
            avisos = [a for a in avisos if a["archivo"] not in viejos] + [
                {"texto": t, **({"dato": leido.sin_impuesto[t]} if t in leido.sin_impuesto else {})} for t in leido.avisos]
    datos = sorted((a["dato"] for a in avisos if "dato" in a and (a["dato"]["fecha"] or "") <= hasta), key=lambda d: -d["importe"])
    return {"avisos": [a["texto"].removeprefix("Xubio: ") for a in avisos if "dato" not in a],
            "sin_impuesto": datos, "sin_impuesto_total": round(sum(d["importe"] for d in datos), 2)}


def lista() -> list[dict]:
    """Todas, para el historial. Las que se crearon y todavía no trajeron nada van con «cargada» en falso."""
    salida = []
    for p in almacen.proyecciones():
        r = calcular(p)
        salida.append({**{k: p[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo")}, "cargada": bool(p["archivos"]), "hasta": r["hasta"], "a_pagar": r["iva"]["a_pagar"], "a_favor": r["a_favor"]})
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
    propio, xubio, arca = _previo(liq), liq.get("iva_xubio"), _de_arca(liq)
    return ([{"origen": "arca", "periodo": arca["periodo"], "completo": True, **{k: arca[k] for k in SALDOS}}] if arca else []) + ([{"origen": "liquidacion", **propio}] if propio else []) + (
        [{"origen": "xubio", "periodo": mes_anterior(liq["periodo"]), "completo": True, **{k: xubio[k] for k in ("saldo_tecnico", "saldo_libre")}}] if xubio else [])


def _de_arca(liq: dict) -> dict | None:
    """El saldo de la declaración presentada, ya sin lo que se compensó en Cuentas Tributarias."""
    a = liq.get("iva_arca")
    if not a or a["periodo"] != mes_anterior(liq["periodo"]):
        return None
    return {**a, "saldo_tecnico": a["tecnico"], "saldo_libre": a["libre"] if a["disponible"] is None else a["disponible"], "explicacion": _explicacion(a), "posterior": a.get("posterior", False)}


def _explicacion(a: dict) -> list[str]:
    """La compensación, en palabras. «Deudas anteriores» y no «IVA»: el saldo de libre disponibilidad también paga otros impuestos."""
    if not a["compensado"]:
        return []
    antes, usado, queda = (calculo.pesos(calculo.dec(a[k])) for k in ("libre", "compensado", "disponible"))
    return [f"Tenía {antes} a favor, pero se usaron {usado} para compensar deudas anteriores.",
            f"Le quedan {queda} a favor." if a["disponible"] else "No le queda saldo a favor."]


def _previo(liq: dict) -> dict | None:
    """Con qué saldos cerró el mes anterior, si se liquidó acá, y si ese mes está completo."""
    previo = almacen.saldos_del_mes_anterior(liq["cliente_id"], liq["periodo"])
    return previo and {"periodo": mes_anterior(liq["periodo"]), **{k: calculo.dec(previo[k]) for k in SALDOS}, "completo": previo["completo"]}


def _vigentes(p: dict) -> tuple[dict, str]:
    """(saldos del mes anterior que van en la cuenta, de dónde salen).

    Primero los que puso la persona; después lo presentado en ARCA, sin lo compensado; después el cierre del mes liquidado acá, si está completo; si no, los de Xubio."""
    if p.get("saldos_a_mano"):
        return {k: p["iva"][k] for k in SALDOS}, "mano"
    arca = _de_arca(p)
    if arca:
        return {k: arca[k] for k in SALDOS}, "arca"
    previo = _previo(p)
    if previo and previo["completo"]:
        return {k: previo[k] for k in SALDOS}, "liquidacion"
    return {k: p["iva"][k] for k in SALDOS}, "xubio" if p.get("iva_xubio") else ""


def calcular(liq: dict, hasta: str | None = None) -> dict:
    if calculo.es_monotributista(liq):
        raise ValueError(_NO_LIQUIDA)
    saldo_de = ""
    if liq["id"].startswith("proy_"):
        saldos, saldo_de = _vigentes(liq)
        liq = {**liq, "iva": {**liq["iva"], **saldos}}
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
    # Los renglones y los signos de la «Posición IVA» de Xubio: en negativo va lo que descuenta o queda a favor del cliente.
    renglones = [
        ("IVA Débito Fiscal", iva["debito"]),
        ("IVA Crédito Fiscal", -iva["credito"]),
        ("IVA Saldo a Favor del período anterior", -iva["tecnico_anterior"]),
        ("IVA Saldo Técnico a Favor del Contribuyente", -iva["saldo_tecnico"]),
        ("IVA Saldo técnico a favor de la ARCA", max(-iva["primer_parrafo"], calculo.CERO)),
        ("Retención de IVA Sufrida", -iva["retenciones"]),
        ("Percepción de IVA Sufrida", -iva["percepciones"]),
        ("IVA Saldo a Favor de Libre Disponibilidad del Período Anterior", -iva["libre_anterior"]),
        *([("Compensaciones", -iva["compensaciones"])] if iva["compensaciones"] else []),
        ("IVA Saldo a Favor de Libre Disponibilidad del Período", -iva["saldo_libre"]),
        ("IVA Saldo del impuesto a favor de la ARCA", iva["a_pagar"]),
    ]
    clases = {a["clase"]: a for a in liq["archivos"]}
    faltan = [calculo.TITULOS[c] for c in ("ventas", "compras") if c not in clases and not liq["comprobantes"][c]]
    if not fuente:
        faltan.append("las retenciones y percepciones de IVA")
    al = _bajado(liq)
    return {
        "hasta": hasta, "desde": f"{liq['periodo']}-01", "fin": fin_de_mes(liq["periodo"]), "tope": _tope(liq["periodo"]), "iva": iva, "a_favor": a_favor,
        "renglones": [{"nombre": n, "importe": i + 0} for n, i in renglones],
        "cantidad": {k: len(v) for k, v in libros.items()}, "fuente": fuente, "faltan": faltan,
        "cargado": al, "vieja": bool(al and al[:10] < hasta), "saldos": _saldos(liq), "saldo_de": saldo_de, "arca": _de_arca(liq),
    }


def resultado(p: dict) -> tuple[str, Decimal, str]:
    """(lo que se destaca al pie, el importe, «pagar» o «favor»)."""
    if p["iva"]["a_pagar"]:
        return "Tiene que pagar de IVA", p["iva"]["a_pagar"], "pagar"
    return ("Tiene IVA a favor" if p["a_favor"] else "No tiene que pagar IVA"), p["a_favor"], "favor"


def _hoja(liq: dict, p: dict) -> borrador.Hoja:
    """La hoja para mandarle al cliente, como la «Posición IVA» de Xubio: la misma que se ve en la vista previa y que baja en Excel."""
    h = borrador.Hoja("Posición IVA", [17, 15, 32, 20])
    h.grilla = False
    h.poner("A5", "Posición IVA", "ytitulo", hasta="D5")
    h.altos[5] = 24
    c = liq["cuit"]
    for f, (rotulo, dato) in enumerate((("Cliente:", liq["cliente"]), ("CUIT:", f"{c[:2]}-{c[2:10]}-{c[10:]}"), ("Período:", _mes(liq["periodo"])),
                                        ("Datos hasta el:", _dia(p["hasta"]))), start=7):
        h.poner(f"A{f}", rotulo, "yrotulo")
        h.poner(f"B{f}", dato, hasta=f"D{f}", texto=True)
    h.poner("A12", "Categoría", "ycab", hasta="C12")
    h.poner("D12", "Saldo", "ycabd")
    h.altos[12] = 20
    for f, r in enumerate(p["renglones"], start=13):
        h.poner(f"A{f}", r["nombre"], "yfila", hasta=f"C{f}")
        h.poner(f"D{f}", float(r["importe"]), "yfila", "dos")
        h.altos[f] = 21
    a = p["arca"]
    if a and a["compensado"] and p["saldo_de"] == "arca":
        # Por qué el saldo anterior es menor que el de la declaración.
        h.poner(f"A{f + 2}", "Compensación de IVA de meses anteriores", "ycab", hasta=f"C{f + 2}")
        h.poner(f"D{f + 2}", "Importe", "ycabd")
        h.altos[f + 2] = 20
        for g, (rotulo, importe) in enumerate((("Saldo a favor (Portal IVA)", a["libre"]), ("Se le restó (lo que debía de meses anteriores)", -a["compensado"]),
                                               ("Saldo a favor final (Cuentas Tributarias)", a["disponible"])), start=f + 3):
            h.poner(f"A{g}", rotulo, "yfila", hasta=f"C{g}")
            h.poner(f"D{g}", float(importe), "yfila", "dos")
            h.altos[g] = 21
        for g, frase in enumerate(a["explicacion"], start=g + 1):
            h.poner(f"A{g}", frase, "ynota", hasta=f"D{g}")
        f = g
    # Lo que el cliente tiene que ver de un vistazo.
    texto, importe, que = resultado(p)
    h.poner(f"A{f + 2}", texto, f"yres{que}", hasta=f"B{f + 2}")
    h.poner(f"C{f + 2}", float(importe), f"yresimporte{que}", "grande", hasta=f"D{f + 2}")
    h.altos[f + 2] = 28
    f += 2
    h.poner(f"A{f + 2}", "Es una estimación con lo registrado hasta esa fecha. Puede cambiar al cerrar el mes.", "ynota", hasta=f"D{f + 2}")
    if p["faltan"]:
        h.poner(f"A{f + 3}", f"Todavía falta: {', '.join(p['faltan'])}.", "yfalta", hasta=f"D{f + 3}")
    return h


def excel(liq: dict, hasta: str | None = None) -> bytes:
    """Va con los importes escritos y no con fórmulas: así se ven también desde el teléfono."""
    libro = Workbook()
    libro.remove(libro.active)
    borrador.escribir(libro, _hoja(liq, calcular(liq, hasta))).page_setup.orientation = "portrait"
    return borrador.guardar(libro)
