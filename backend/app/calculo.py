"""Cálculo de la liquidación de IIBB (Convenio Multilateral) e IVA.

Es la hoja «Liq» del FO 04-03. Acá no se lee ni se guarda nada: entra la
liquidación (datos leídos + lo que cargó la persona) y salen los resultados.
Los importes se calculan con Decimal y se redondean a centavos.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

JURISDICCIONES = {
    901: "CABA", 902: "Buenos Aires", 903: "Catamarca", 904: "Córdoba", 905: "Corrientes",
    906: "Chaco", 907: "Chubut", 908: "Entre Ríos", 909: "Formosa", 910: "Jujuy",
    911: "La Pampa", 912: "La Rioja", 913: "Mendoza", 914: "Misiones", 915: "Neuquén",
    916: "Río Negro", 917: "Salta", 918: "San Juan", 919: "San Luis", 920: "Santa Cruz",
    921: "Santa Fe", 922: "Santiago del Estero", 923: "Tierra del Fuego", 924: "Tucumán",
}

# Adicionales del FO 04-03: San Juan, 20 % del impuesto; Tierra del Fuego, 0,5 % de la base.
ADICIONAL_IMPUESTO = {918: Decimal("0.2")}
ADICIONAL_BASE = {923: Decimal("0.005")}
CHACO = 906  # Tiene dos 10 % distintos, los dos sobre el impuesto: se pregunta cuáles le tocan al cliente.

# SIRCREB y SIRTAC (de SIFERE) informan la misma plata que las recaudaciones de ARBA para Buenos Aires.
# Manda SIFERE: es lo que figura en «Retenciones y coeficientes». Lo de ARBA queda para el detalle por banco.
MISMO_DINERO = {"sircreb": "arba_banc", "sirtac": "arba_tarj"}
# Lo que hace falta para cerrar el mes: (clase, cómo se llama, jurisdicción que lo pide).
ESPERADOS = (
    ("agip_per", "percepciones de AGIP", 901), ("agip_ret", "retenciones de AGIP", 901),
    ("arba_per", "percepciones de ARBA", 902), ("arba_ret", "retenciones de ARBA", 902),
    ("arba_banc", "recaudaciones bancarias de ARBA", 902), ("arca", "retenciones y percepciones de ARCA", None),
)
ALICUOTAS_IVA = ("21", "10.5", "27", "5", "2.5")
CERO = Decimal("0")
CENTAVO = Decimal("0.01")


TITULOS = {"ventas": "el Libro IVA Ventas", "compras": "el Libro IVA Compras", "ventas_provincia": "Ventas por Provincia de Xubio", **{c: t for c, t, _ in ESPERADOS}}


def faltantes(liq: dict) -> list[str]:
    """Los archivos sin los cuales no se puede armar el Excel."""
    cargadas = {a["clase"] for a in liq.get("archivos", [])}
    codigos = {j["codigo"] for j in liq["jurisdicciones"]}
    obligatorios = [c for c in ("ventas", "compras") if c not in cargadas and not liq["comprobantes"][c]]
    if nuevas(liq) and liq["comprobantes"]["ventas"] and not hay_provincias(liq):
        obligatorios.append("ventas_provincia")
    return obligatorios + [c for c, _, j in ESPERADOS if c not in cargadas and (j is None or j in codigos)]


def dec(valor) -> Decimal:
    return Decimal(str(valor)) if valor not in (None, "") else CERO


def redondear(valor: Decimal) -> Decimal:
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def pesos(valor: Decimal) -> str:
    """1234.5 -> «$ 1.234,50», para los textos de los controles."""
    return "$ " + f"{valor:,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")


def _dia(iso: str) -> str:
    return f"{iso[8:]}/{iso[5:7]}/{iso[:4]}"


def nombre_jurisdiccion(codigo: int) -> str:
    return f"{codigo} {JURISDICCIONES.get(codigo, '')}".strip()


# --- Jurisdicciones nuevas y ventas por provincia ---------------------------------------
#
# Una jurisdicción que se da de alta no tiene coeficiente hasta la declaración anual (CM05, en abril):
# mientras tanto tributa por todo lo vendido en esa provincia. Eso se saca de la base y el resto
# se reparte entre las demás con su coeficiente.


def _plano(texto) -> str:
    sin = unicodedata.normalize("NFKD", str(texto or ""))
    return " ".join("".join(c for c in sin if not unicodedata.combining(c)).lower().split())


_PROVINCIAS = {_plano(n): c for c, n in JURISDICCIONES.items()} | {
    "ciudad autonoma de buenos aires": 901, "ciudad de buenos aires": 901, "capital federal": 901, "provincia de buenos aires": 902}


def codigo_provincia(nombre) -> int | None:
    """«Ciudad Autónoma de Buenos Aires» -> 901. También vale el código delante: «921 - Santa Fe»."""
    plano = _plano(nombre)
    if m := re.match(r"(9[0-2]\d)\b", plano):
        return int(m[1]) if int(m[1]) in JURISDICCIONES else None
    return 923 if plano.startswith("tierra del fuego") else _PROVINCIAS.get(plano)


def clave_comprobante(tipo: str, numero: str) -> str:
    """El mismo comprobante en el Libro IVA («Factura», «A-00003-00000012») y en Ventas por Provincia
    («Factura de Venta N° A-00003-00000012»). El tipo va: una factura y una nota de crédito pueden llevar el mismo número."""
    que = "C" if "credito" in _plano(tipo) else "D" if "debito" in _plano(tipo) else "F"
    m = re.search(r"([A-Z])?[-\s]*0*(\d+)-0*(\d+)\s*$", str(numero).upper())
    return f"{que} {m[1] or ''}-{m[2]}-{m[3]}" if m else f"{que} {str(numero).strip().upper()}"


def nuevas(liq: dict) -> list[int]:
    """Las jurisdicciones que todavía no tienen coeficiente."""
    return [int(j["codigo"]) for j in liq["jurisdicciones"] if j.get("nueva")]


def hay_provincias(liq: dict) -> bool:
    return any(a["clase"] == "ventas_provincia" for a in liq.get("archivos", [])) or bool(liq["comprobantes"].get("provincias")) \
        or any(v.get("provincia") for v in liq["comprobantes"]["ventas"])


def provincias_de_ventas(liq: dict) -> list[str]:
    """La provincia de cada venta, en el orden del Libro IVA. Vacía si no se sabe."""
    informadas = {p["clave"]: p["provincia"] for p in liq["comprobantes"].get("provincias", [])}
    return [v.get("provincia") or informadas.get(clave_comprobante(v["tipo"], v["numero"]), "") for v in liq["comprobantes"]["ventas"]]


def importe_de_base(liq: dict, venta: dict) -> Decimal:
    """Lo que esa venta suma a la base de IIBB: el neto, o el total si es monotributista."""
    return dec(venta["total"]) if es_monotributista(liq) else sum((dec(venta["neto"].get(a)) for a in ALICUOTAS_IVA), CERO)


def ventas_por_provincia(liq: dict) -> dict[str, Decimal]:
    """Cuánto suma a la base cada provincia, con el nombre de la jurisdicción. «» es lo que no tiene provincia."""
    total: dict[str, Decimal] = {}
    for venta, provincia in zip(liq["comprobantes"]["ventas"], provincias_de_ventas(liq)):
        nombre = JURISDICCIONES.get(codigo_provincia(provincia), provincia)
        total[nombre] = total.get(nombre, CERO) + importe_de_base(liq, venta)
    return total


# --- Libros IVA -----------------------------------------------------------------


def _totales_libro(filas: list[dict]) -> dict:
    por_alicuota = []
    for alicuota in ALICUOTAS_IVA:
        neto = sum((dec(f["neto"].get(alicuota)) for f in filas), CERO)
        iva = sum((dec(f["iva"].get(alicuota)) for f in filas), CERO)
        # Las tres de siempre se muestran aunque estén en cero, como en la planilla.
        if neto or iva or alicuota in ("21", "10.5", "27"):
            por_alicuota.append({"alicuota": alicuota, "neto": neto, "iva": iva, "total": neto + iva})
    return {
        "cantidad": len(filas),
        "por_alicuota": por_alicuota,
        "neto": sum((a["neto"] for a in por_alicuota), CERO),
        "iva": sum((a["iva"] for a in por_alicuota), CERO),
        "no_gravado": sum((dec(f["no_gravado"]) for f in filas), CERO),
        "total": sum((dec(f["total"]) for f in filas), CERO),
    }


# --- Retenciones, percepciones y recaudaciones -------------------------------------


def presentes(movimientos: list[dict]) -> set:
    """Lo que hay cargado: cada clase y cada (clase, jurisdicción). Es lo que necesita `se_toma`."""
    return {m["clase"] for m in movimientos} | {(m["clase"], m["impuesto"]) for m in movimientos}


def se_toma(m: dict, clases: set) -> bool:
    """Si un movimiento descuenta: es del organismo y no está repetido en otro archivo (ver MISMO_DINERO).

    `clases` sale de `presentes`: lo de ARBA no se toma si SIFERE informó esa misma jurisdicción.
    """
    sifere = next((s for s, arba in MISMO_DINERO.items() if arba == m["clase"]), None)
    return m["origen"] == "organismo" and not (sifere and (sifere, m["impuesto"]) in clases)


def _creditos(movimientos: list[dict]) -> dict[tuple, Decimal]:
    """Suma lo informado por los organismos: (jurisdicción o «IVA», tipo) -> importe.

    Las recaudaciones de Buenos Aires pueden venir dos veces: las bancarias de ARBA
    son las de SIRCREB y las de tarjetas, las de SIRTAC. Si está lo de SIFERE, manda eso.
    """
    clases = presentes(movimientos)
    total: dict[tuple, Decimal] = {}
    for m in movimientos:
        if not se_toma(m, clases):
            continue
        clave = (m["impuesto"], m["tipo"])
        total[clave] = total.get(clave, CERO) + dec(m["importe"])
    return total


def _cruce(movimientos: list[dict], impuesto, tipo: str, titulo: str) -> dict | None:
    """Compara lo contabilizado en Xubio con lo que informó el organismo."""
    clases = presentes(movimientos)
    organismo = [m for m in movimientos if se_toma(m, clases) and m["impuesto"] == impuesto and m["tipo"] == tipo]
    # SIRCREB da un total por provincia; ARBA, la misma plata banco por banco. Si suman igual, se compara con el detalle.
    detalle = [m for m in movimientos if m["origen"] == "organismo" and m["clase"] in MISMO_DINERO.values() and m["impuesto"] == impuesto and m["tipo"] == tipo]
    if organismo and not all(o["cuit"] for o in organismo) and detalle and all(d["cuit"] for d in detalle) and \
            abs(sum((dec(d["importe"]) for d in detalle), CERO) - sum((dec(o["importe"]) for o in organismo), CERO)) <= CENTAVO:
        organismo = detalle
    xubio = [m for m in movimientos if m["origen"] == "xubio" and m["impuesto"] == impuesto and m["tipo"] == tipo]
    if not organismo and not xubio:
        return None
    pendientes = list(organismo)
    solo_xubio = []
    for m in xubio:
        par = next((o for o in pendientes
                    if o["cuit"] == m["cuit"] and abs(dec(o["importe"]) - dec(m["importe"])) <= CENTAVO), None)
        if par:
            pendientes.remove(par)
        else:
            solo_xubio.append(m)
    if not all(o["cuit"] for o in organismo):
        # SIRCREB y SIRTAC informan un total por provincia, sin agentes: se compara el total.
        solo_xubio, pendientes = [{**m, "cuit": ""} for m in xubio], list(organismo)
    # Un banco puede estar en Xubio en un solo renglón y en el organismo en varios: si el agente suma lo mismo, coincide.
    agentes = []
    for quien in dict.fromkeys(m["cuit"] for m in solo_xubio + pendientes):
        en_x, en_o = ([m for m in lado if m["cuit"] == quien] for lado in (solo_xubio, pendientes))
        x, o = (sum((dec(m["importe"]) for m in lado), CERO) for lado in (en_x, en_o))
        if en_x and en_o and abs(x - o) <= CENTAVO:
            solo_xubio = [m for m in solo_xubio if m["cuit"] != quien]
            pendientes = [m for m in pendientes if m["cuit"] != quien]
        else:
            agentes.append({"cuit": quien, "nombre": next((m["nombre"] for m in en_x + en_o if m["nombre"]), quien) if quien else "Total", "xubio": x, "organismo": o})
    total_o = sum((dec(m["importe"]) for m in organismo), CERO)
    total_x = sum((dec(m["importe"]) for m in xubio), CERO)
    return {
        "titulo": titulo, "total_organismo": total_o, "total_xubio": total_x,
        "diferencia": total_x - total_o, "coinciden": len(xubio) - len(solo_xubio),
        "solo_xubio": solo_xubio, "solo_organismo": pendientes, "agentes": agentes,
    }


# --- IIBB ------------------------------------------------------------------------


def _porcentaje(valor: Decimal) -> str:
    return f"{valor.normalize():f}".replace(".", ",") + " %"


def _variables(codigo: int, j: dict, impuesto: Decimal, base: Decimal) -> list[dict]:
    """Lo que se le suma o se le resta al impuesto: lo fijo de la planilla y lo que cargó la persona."""
    fijas = [(ADICIONAL_IMPUESTO, "impuesto"), (ADICIONAL_BASE, "base")]
    lista = [{"signo": "suma", "porcentaje": tabla[codigo] * 100, "sobre": sobre, "motivo": "adicional de la provincia"} for tabla, sobre in fijas if codigo in tabla]
    lista += [{**v, "porcentaje": dec(v["porcentaje"])} for v in j.get("variables") or []]
    return [{**v, "importe": redondear((base if v["sobre"] == "base" else impuesto) * v["porcentaje"] / 100) * (-1 if v["signo"] == "resta" else 1)} for v in lista]


def formula_variables(j: dict, impuesto: str, base: str) -> str:
    """Lo mismo que `_variables`, solo lo que cargó la persona, para sumar a la fórmula de la celda IMPUESTO."""
    return "".join(f"{'-' if v['signo'] == 'resta' else '+'}ROUND(({base if v['sobre'] == 'base' else impuesto})*{dec(v['porcentaje']) / 100:f},2)"
                   for v in j.get("variables") or [] if v["porcentaje"])


def _explicar_variables(fila: dict) -> str:
    """«Chaco: al impuesto de $ 1.000,00 se le restó el 10 % ($ 100,00). Queda en $ 900,00.»"""
    partes = [f"se le {'restó' if v['signo'] == 'resta' else 'sumó'} el {_porcentaje(v['porcentaje'])}{' de la base' if v['sobre'] == 'base' else ''} "
              f"({pesos(abs(v['importe']))}{', ' + v['motivo'] if v['motivo'] else ''})" for v in fila["variables"] if v["importe"]]
    return f"{fila['nombre']}: al impuesto de {pesos(fila['impuesto'])} {' y '.join(partes)}. Queda en {pesos(fila['impuesto'] + fila['adicional'])}." if partes else ""


def _iibb(liq: dict, base: Decimal, creditos: dict) -> dict:
    transporte = dec(liq.get("transporte", {}).get("base"))
    alicuota_transporte = dec(liq.get("transporte", {}).get("alicuota"))
    sin_coeficiente = set(nuevas(liq))
    juntar = bool(liq.get("juntar_otras") and liq["jurisdicciones"] and hay_provincias(liq))
    por_provincia = ventas_por_provincia(liq) if sin_coeficiente or juntar else {}
    propias = {c: redondear(por_provincia.get(JURISDICCIONES[c], CERO)) for c in sin_coeficiente}
    # En la provisión, lo vendido donde el cliente no está dado de alta va entero a la jurisdicción que más vendió.
    dadas = {int(j["codigo"]): dec(j.get("coeficiente")) for j in liq["jurisdicciones"]}
    otras = {n: v for n, v in por_provincia.items() if v and codigo_provincia(n) not in dadas} if juntar else {}
    mayor = max(dadas, key=lambda c: (por_provincia.get(JURISDICCIONES.get(c), CERO), dadas[c])) if otras else None
    sumado = sum(otras.values(), CERO)
    general = base - sum(propias.values(), CERO) - sumado
    filas = []
    for j in liq["jurisdicciones"]:
        codigo = int(j["codigo"])
        coeficiente = CERO if codigo in propias else dec(j.get("coeficiente"))
        alicuota = dec(j.get("alicuota"))
        # El transporte automotor tributa en CABA con otra alícuota: sale de la base general.
        base_transporte = redondear(transporte * coeficiente) if codigo == 901 else CERO
        imponible = propias[codigo] if codigo in propias else redondear(general * coeficiente) - base_transporte
        if codigo == mayor:
            imponible += redondear(sumado)
        neto = imponible + dec(j.get("ajuste_base"))
        impuesto = redondear(neto * alicuota / 100) + redondear(base_transporte * alicuota_transporte / 100)
        variables = _variables(codigo, j, impuesto, neto + base_transporte)
        adicional = sum((v["importe"] for v in variables), CERO)
        retenciones = creditos.get((codigo, "retencion"), CERO)
        percepciones = creditos.get((codigo, "percepcion"), CERO)
        recaudaciones = creditos.get((codigo, "recaudacion"), CERO)
        anterior = dec(j.get("saldo_anterior"))
        saldo = impuesto + adicional - retenciones - percepciones - recaudaciones - anterior
        a_pagar = max(saldo, CERO)
        filas.append({
            "codigo": codigo, "nombre": JURISDICCIONES.get(codigo, str(codigo)), "nueva": codigo in propias,
            "coeficiente": coeficiente, "imponible": imponible, "ajuste_base": dec(j.get("ajuste_base")),
            "base_transporte": base_transporte, "neto": neto, "alicuota": alicuota,
            "impuesto": impuesto, "adicional": adicional, "variables": variables, "retenciones": retenciones,
            "percepciones": percepciones, "recaudaciones": recaudaciones, "saldo_anterior": anterior,
            "a_pagar": a_pagar, "a_favor": max(-saldo, CERO),
        })
    columnas = ("coeficiente", "imponible", "ajuste_base", "base_transporte", "neto", "impuesto", "adicional",
                "retenciones", "percepciones", "recaudaciones", "saldo_anterior", "a_pagar", "a_favor")
    total = {c: sum((f[c] for f in filas), CERO) for c in columnas}
    # Si todas son nuevas no hay coeficientes: está bien siempre que no quede nada sin repartir.
    completo = total["coeficiente"] == 1 or bool(filas) and len(propias) == len(filas) and not general
    return {"filas": filas, "total": total, "general": general, "reparto_ok": completo,
            "avisos_impuesto": [t for f in filas if (t := _explicar_variables(f))],
            "otras": otras, "mayor": mayor, "sumado": redondear(sumado),
            "por_provincia": [{"nombre": n, "importe": v} for n, v in sorted(por_provincia.items(), key=lambda x: -x[1])]}


# --- IVA -------------------------------------------------------------------------


def _iva(liq: dict, ventas: dict, compras: dict, creditos: dict) -> dict:
    manual = liq.get("iva", {})
    ajuste = dec(manual.get("ajuste_cf"))
    tecnico_anterior = dec(manual.get("saldo_tecnico"))
    libre_anterior = dec(manual.get("saldo_libre"))
    compensaciones = dec(manual.get("compensaciones"))
    percepciones = creditos.get(("IVA", "percepcion"), CERO)
    retenciones = creditos.get(("IVA", "retencion"), CERO)

    debito, credito = ventas["iva"], compras["iva"] + ajuste
    # 1er párrafo: solo absorbe débito fiscal. 2do: retenciones, percepciones y libre disponibilidad.
    primer = tecnico_anterior - (debito - credito)
    segundo = percepciones + retenciones + libre_anterior + compensaciones
    tecnico = max(primer, CERO)
    resto = segundo + min(primer, CERO)
    return {
        "debito": debito, "credito": credito, "ajuste_cf": ajuste, "subtotal": debito - credito,
        "percepciones": percepciones, "retenciones": retenciones,
        "tecnico_anterior": tecnico_anterior, "libre_anterior": libre_anterior, "compensaciones": compensaciones,
        "primer_parrafo": primer, "segundo_parrafo": segundo,
        "a_pagar": max(-resto, CERO), "saldo_tecnico": tecnico, "saldo_libre": max(resto, CERO),
    }


def posicion_iva(liq: dict, ventas: list[dict], compras: list[dict], creditos: dict) -> dict:
    """La misma cuenta, pero con una parte de los comprobantes: es la que usa la proyección."""
    return _iva(liq, _totales_libro(ventas), _totales_libro(compras), creditos)


# --- Asientos --------------------------------------------------------------------


def _asiento(renglones: list[tuple[str, str, Decimal, Decimal]]) -> dict:
    filas = []
    for cuenta, detalle, debe, haber in renglones:
        # Un importe negativo (una nota de crédito que supera al resto) va del otro lado.
        debe, haber = max(debe, CERO) + max(-haber, CERO), max(haber, CERO) + max(-debe, CERO)
        if debe or haber:
            filas.append({"cuenta": cuenta, "detalle": detalle, "debe": debe, "haber": haber})
    total_debe = sum((f["debe"] for f in filas), CERO)
    total_haber = sum((f["haber"] for f in filas), CERO)
    return {"filas": filas, "debe": total_debe, "haber": total_haber, "balancea": total_debe == total_haber}


def _asiento_iibb(iibb: dict) -> dict:
    total = iibb["total"]
    r = [("4,1,01,00", "Ingresos Brutos", total["impuesto"] + total["adicional"], CERO)]
    codigos_percepcion = {901: "1,1,03,06", 902: "1,1,03,08"}
    for f in iibb["filas"]:
        r.append(("", f"Saldo a favor IIBB {f['nombre']}", f["a_favor"], CERO))
    for f in iibb["filas"]:
        n = f["nombre"]
        r += [
            (codigos_percepcion.get(f["codigo"], ""), f"Percepción de IIBB {n}", CERO, f["percepciones"]),
            ("", f"Retención de IIBB {n}", CERO, f["retenciones"]),
            ("", f"Recaudación bancaria de IIBB {n}", CERO, f["recaudaciones"]),
            ("", f"Saldo a favor IIBB {n} (período anterior)", CERO, f["saldo_anterior"]),
        ]
    r.append(("", "Ingresos Brutos a pagar", CERO, total["a_pagar"]))
    return _asiento(r)


def _asiento_iva(iva: dict, compras: dict) -> dict:
    cuentas = {"27": "1,1,03,15", "21": "1,1,03,01", "10.5": "1,1,03,09"}
    r = [
        ("2,1,02,01", "IVA débito fiscal", iva["debito"], CERO),
        ("1,1,03,13", "IVA a favor 1º párrafo", iva["saldo_tecnico"], CERO),
        ("1,1,03,14", "IVA a favor 2º párrafo", iva["saldo_libre"], CERO),
    ]
    for a in compras["por_alicuota"]:
        r.append((cuentas.get(a["alicuota"], ""), f"IVA crédito fiscal {a['alicuota'].replace('.', ',')}%", CERO, a["iva"]))
    r += [
        ("", "Ajuste de crédito fiscal", CERO, iva["ajuste_cf"]),
        ("1,1,03,03", "Percepción de IVA", CERO, iva["percepciones"]),
        ("", "Retención de IVA", CERO, iva["retenciones"]),
        ("1,1,03,13", "IVA a favor 1º párrafo (período anterior)", CERO, iva["tecnico_anterior"]),
        ("1,1,03,14", "IVA a favor 2º párrafo (período anterior)", CERO, iva["libre_anterior"]),
        ("", "Compensaciones", CERO, iva["compensaciones"]),
        ("", "IVA a pagar", CERO, iva["a_pagar"]),
    ]
    return _asiento(r)


# --- Controles -------------------------------------------------------------------


def _controlar_nuevas(liq: dict, iibb: dict, agregar) -> None:
    """Lo propio de las jurisdicciones nuevas: que estén las provincias y que el coeficiente no haya salido ya."""
    propias = [f for f in iibb["filas"] if f["nueva"]]
    if not propias or not liq["comprobantes"]["ventas"]:
        return
    nombres = ", ".join(f["nombre"] for f in propias)
    if not hay_provincias(liq):
        return agregar("error", "Falta cargar Ventas por Provincia", f"{nombres}: es nueva y tributa por lo vendido en esa provincia. Sin ese informe la base da cero.",
                       "Traelo con el bot de Xubio o cargalo en Archivos (Xubio, Impuestos, Ventas por Provincia).")
    for f in propias:
        if f["imponible"]:
            agregar("ok", f"{f['nombre']} es nueva: tributa por sus ventas ({pesos(f['imponible'])}) y el resto se reparte por coeficiente")
        else:
            agregar("aviso", f"{f['nombre']} es nueva y no tiene ventas en el mes", "Su base da cero.", "Si le vendió a esa provincia, revisá la provincia del comprobante en Xubio.")
    sin = [v["numero"] for v, p in zip(liq["comprobantes"]["ventas"], provincias_de_ventas(liq)) if not p]
    if sin:
        agregar("aviso", f"Hay {len(sin)} venta(s) sin provincia", ", ".join(sin[:8]) + (f" y {len(sin) - 8} más." if len(sin) > 8 else "."),
                "Se repartieron por coeficiente. Volvé a traer Ventas por Provincia o completá la provincia en Xubio.")
    propios = {f["nombre"] for f in iibb["filas"]}
    otras = [x for x in iibb["por_provincia"] if x["nombre"] and x["nombre"] not in propios and x["importe"]]
    if otras:
        agregar("aviso", "Hay ventas en provincias donde el cliente no está", "; ".join(f"{x['nombre']}: {pesos(x['importe'])}" for x in otras[:6]) + ".",
                "Se repartieron por coeficiente entre las demás. Si está dado de alta en alguna, agregala en Cálculo, Ingresos Brutos.")
    anio, mes = map(int, liq["periodo"].split("-"))
    for j in liq["jurisdicciones"]:
        alta = j.get("alta")
        # Con el alta se sabe qué abril le toca; sin el alta, se pregunta en abril.
        if j.get("nueva") and (anio * 12 + mes >= (int(alta[:4]) + 1) * 12 + 4 if alta else mes == 4):
            agregar("aviso", f"Revisá si {JURISDICCIONES[int(j['codigo'])]} ya tiene coeficiente",
                    "En abril la declaración anual (CM05) fija los coeficientes de todas las jurisdicciones" + (f" y esta es de {alta[5:7]}/{alta[:4]}." if alta else "."),
                    "Destildá «Nueva» y cargá los coeficientes nuevos, también en Clientes.")


def _controlar_variables(liq: dict, iibb: dict, agregar) -> None:
    """Lo que se le sumó o restó al impuesto se dice siempre: en el Excel queda adentro de la columna IMPUESTO."""
    por_codigo = {int(j["codigo"]): j for j in liq["jurisdicciones"]}
    for f in iibb["filas"]:
        texto = _explicar_variables(f)
        if any(not v["porcentaje"] for v in f["variables"]):
            agregar("aviso", f"Falta el porcentaje de la variable de {f['nombre']}", "Está marcada, pero en cero no suma ni resta nada.", "Completalo en Cálculo, Ingresos Brutos, o quitá la variable.")
        if f["impuesto"] > 0 > f["impuesto"] + f["adicional"]:
            agregar("error", f"En {f['nombre']} se resta más que el impuesto", texto, "Revisá el porcentaje y sobre qué se calcula en Cálculo, Ingresos Brutos.")
        elif texto:
            agregar("ok", texto)
        if f["codigo"] == CHACO and por_codigo[CHACO].get("variables") is None:
            agregar("aviso", "Falta decir qué 10 % se aplica en Chaco",
                    "Hay dos, los dos sobre el impuesto: el adicional de la Ley 666-K, que se suma, y la bonificación de la Ley 2077-F, que se resta y es para quien cumple y tiene sede en Chaco. Todavía no se aplicó ninguno.",
                    "Elegilo en Cálculo, Ingresos Brutos, y también en Clientes para los meses que siguen.")


def _controles(liq: dict, ventas: dict, iibb: dict, asientos: list[dict], cruces: list[dict]) -> list[dict]:
    salida = []

    def agregar(nivel: str, titulo: str, detalle: str = "", hacer: str = ""):
        """`detalle` dice qué pasa; `hacer`, cómo se resuelve."""
        salida.append({"nivel": nivel, "titulo": titulo, "detalle": detalle, "hacer": hacer})

    cargadas = {a["clase"] for a in liq.get("archivos", [])}
    suma = iibb["total"]["coeficiente"]
    if not iibb["filas"]:
        agregar("error", "No hay jurisdicciones cargadas", "Sin coeficientes no se puede repartir la base de IIBB.", "Agregalas en Cálculo, Ingresos Brutos.")
    elif not iibb["reparto_ok"] and all(f["nueva"] for f in iibb["filas"]):
        agregar("error", f"Quedan {pesos(iibb['general'])} de ventas sin repartir", "Todas las jurisdicciones son nuevas y hay ventas de otras provincias.",
                "Agregá en Cálculo, Ingresos Brutos, la jurisdicción que falta, con su coeficiente.")
    elif not iibb["reparto_ok"]:
        agregar("error", "Los coeficientes no suman 1", f"Suman {str(suma.normalize()).replace('.', ',')}: parte de la base queda sin repartir o se reparte de más.",
                "Corregilos en Cálculo, Ingresos Brutos.")
    elif suma:
        agregar("ok", "Los coeficientes suman 1")
    _controlar_nuevas(liq, iibb, agregar)
    _controlar_variables(liq, iibb, agregar)
    sin_alicuota = [f["nombre"] for f in iibb["filas"] if f["neto"] and not f["alicuota"]]
    if sin_alicuota:
        agregar("error", "Falta la alícuota", f"Sin alícuota el impuesto da cero: {', '.join(sin_alicuota)}.", "Cargala en Cálculo, Ingresos Brutos.")

    periodo = liq["periodo"]
    for libro, titulo in (("ventas", "Ventas"), ("compras", "Compras")):
        filas = liq["comprobantes"][libro]
        if not filas:
            agregar("error" if libro not in cargadas else "aviso", f"No hay comprobantes de {titulo}", "El archivo no trae ninguno para este mes.", f"Cargá el Libro IVA {titulo} del período en Archivos.")
            continue
        fuera = [f for f in filas if not f["fecha"].startswith(periodo)]
        if fuera:
            agregar("aviso", f"{titulo}: {len(fuera)} comprobante(s) con fecha de otro mes",
                    "; ".join(f"{f['numero']} de {f['nombre']} ({_dia(f['fecha'])})" for f in fuera[:5]) + (f" y {len(fuera) - 5} más." if len(fuera) > 5 else "."),
                    "Están sumados. Fijate si corresponden a este mes; si no, corregilos en Xubio y volvé a cargar el libro.")
        repetidos = [c for c, n in Counter((f["cuit"], f["tipo"], f["numero"], str(f["total"])) for f in filas).items() if n > 1]
        if repetidos:
            agregar("error", f"{titulo}: comprobantes repetidos", "; ".join(f"{c[1]} {c[2]}" for c in repetidos[:5]) + ". Se están sumando dos veces.",
                    "Borrá el repetido en Xubio y volvé a cargar el libro.")
        mal = []
        for f in filas:
            for a in ALICUOTAS_IVA:
                if abs(dec(f["neto"].get(a)) * dec(a) / 100 - dec(f["iva"].get(a))) > 1:
                    mal.append(f["numero"])
        if mal:
            agregar("aviso", f"{titulo}: el IVA no coincide con el neto en {len(mal)} comprobante(s)", ", ".join(mal[:8]) + ".",
                    "Abrilos en Xubio y revisá el neto y la alícuota.")
        if not (fuera or repetidos or mal):
            agregar("ok", f"{titulo}: {len(filas)} comprobantes, todos del período y con el IVA bien calculado")

    if ventas["no_gravado"] and not es_monotributista(liq):
        agregar("aviso", f"Hay {pesos(ventas['no_gravado'])} de ventas no gravadas o exentas",
                "No se suman a la base de IIBB.", "Si tributan, cargalas como ajuste de base en Cálculo, Ingresos Brutos.")

    codigos = {f["codigo"] for f in iibb["filas"]}
    faltan = [t for c, t, j in ESPERADOS if c not in cargadas and (j is None or j in codigos)]
    if faltan:
        agregar("aviso", f"Falta cargar: {', '.join(faltan)}",
                "Hasta tenerlos, el importe a pagar puede estar de más.", "Cargalos en Archivos. Si en el mes no hubo, marcá «No hubo en el mes».")
    if liq.get("sirtac") and "sirtac" not in cargadas:
        agregar("aviso", "Falta lo de SIRTAC",
                "El cliente tiene SIRTAC (retenciones de tarjetas) y no está cargado: la hoja «Sirtac» queda en cero.",
                "Traelo con el bot de ARCA (SIFERE, Deducciones, SIRTAC) o cargá el PDF en Archivos.")
    if "sircar_per" not in cargadas and "sircar_ret" not in cargadas and (otras := sorted(c for c in codigos if 903 <= c <= 923)):
        agregar("aviso", "Falta lo de SIRCAR", f"Ahí están las retenciones y percepciones de {', '.join(JURISDICCIONES[c] for c in otras)}.",
                "Traelo con el bot de ARCA (SIFERE, Deducciones, SIRCAR) o cargá los Excel en Archivos.")
    if not any(dec(j.get("saldo_anterior")) for j in liq["jurisdicciones"]) \
            and not any(dec(liq.get("iva", {}).get(k)) for k in ("saldo_tecnico", "saldo_libre")):
        agregar("aviso", "Los saldos a favor del mes anterior están en cero",
                "Un saldo a favor se descuenta de lo que hay que pagar.", "Traé el de IIBB de SIFERE en Archivos. El de IVA cargalo en Cálculo, IVA.")
    sifere = liq.get("sifere") or {}
    for f in iibb["filas"]:
        clave, nombre = str(f["codigo"]), f["nombre"]
        declarado = sifere.get("anterior", {}).get(clave)
        if declarado is not None and abs(dec(declarado) - f["saldo_anterior"]) > CENTAVO:
            agregar("aviso", f"El saldo anterior de {nombre} no es el que se declaró",
                    f"Acá dice {pesos(f['saldo_anterior'])} y la declaración del mes anterior en SIFERE, {pesos(dec(declarado))}.",
                    "Poné el de SIFERE en Cálculo, Ingresos Brutos, salvo que se haya rectificado.")
        presentado = sifere.get("presentado", {}).get(clave)
        if presentado is not None:
            resultado_mes = f["a_favor"] - f["a_pagar"]
            if abs(dec(presentado) - resultado_mes) > 1:
                en = lambda v: f"{pesos(abs(v))} {'a favor' if v >= 0 else 'a pagar'}"  # noqa: E731
                agregar("aviso", f"{nombre}: este mes ya se presentó en SIFERE con otro resultado",
                        f"Se declaró {en(dec(presentado))} y acá da {en(resultado_mes)}: {pesos(abs(dec(presentado) - resultado_mes))} de diferencia.",
                        "Consultá con quien firma si se rectifica o si la diferencia se toma en un mes siguiente.")
            else:
                agregar("ok", f"{nombre}: coincide con lo presentado en SIFERE")
    chicos = [(n, v) for n, v in [(f"IIBB {f['nombre']}", f["saldo_anterior"]) for f in iibb["filas"]]
              + [("IVA, saldo técnico", dec(liq.get("iva", {}).get("saldo_tecnico"))), ("IVA, libre disponibilidad", dec(liq.get("iva", {}).get("saldo_libre")))]
              if 0 < abs(v) < 1]
    if chicos:
        agregar("aviso", "Hay un saldo anterior de centavos", "; ".join(f"{n}: {pesos(v)}" for n, v in chicos) + ". Cambia lo que hay que pagar.",
                "Parece cargado por error. Si el mes anterior no dejó saldo, poné 0 en Cálculo.")
    for clase in sorted({m["clase"] for m in liq["movimientos"] if m["origen"] == "organismo" and m["tipo"] != "recaudacion"}):
        fuera = [m for m in liq["movimientos"] if m["clase"] == clase and m["fecha"] and not m["fecha"].startswith(periodo)]
        if fuera:
            agregar("aviso", f"{clase.replace('_', ' ').upper()}: {len(fuera)} registro(s) con fecha de otro mes",
                    "; ".join(f"{m['nombre'] or m['cuit']} {m['fecha'][8:]}/{m['fecha'][5:7]} {pesos(dec(m['importe']))}" for m in fuera[:5]) + ".",
                    "Están sumados. Fijate si corresponden a este mes.")

    for clase, clase_arba in MISMO_DINERO.items():
        otro = sum((dec(m["importe"]) for m in liq["movimientos"] if m["clase"] == clase and m["impuesto"] == 902), CERO)
        arba = sum((dec(m["importe"]) for m in liq["movimientos"] if m["clase"] == clase_arba), CERO)
        if otro and arba and otro != arba:
            agregar("aviso", f"{clase.upper()} y ARBA informan recaudaciones distintas para Buenos Aires",
                    f"{clase.upper()}: {pesos(otro)}. ARBA: {pesos(arba)}.", f"Se usa lo de {clase.upper()}, que es lo que figura en SIFERE. Si el de ARBA es el correcto, quitá el de {clase.upper()} en Archivos.")

    sin_fila = {m["impuesto"] for m in liq["movimientos"] if m["origen"] == "organismo" and m["impuesto"] != "IVA"}
    sin_fila -= {f["codigo"] for f in iibb["filas"]}
    for codigo in sorted(sin_fila):
        agregar("aviso", f"Hay retenciones o percepciones de {nombre_jurisdiccion(codigo)}",
                "Esa jurisdicción no está en la liquidación, así que no se están tomando.", "Agregala en Cálculo, Ingresos Brutos, si el cliente tributa ahí.")

    for c in cruces:
        organismo = c["titulo"].split("(")[-1].rstrip(")")
        if c["agentes"]:
            distintos = "; ".join(f"{a['nombre']}: Xubio {pesos(a['xubio'])}, {organismo} {pesos(a['organismo'])}" for a in c["agentes"][:4])
            resto = f" y {len(c['agentes']) - 4} agentes más" if len(c["agentes"]) > 4 else ""
            cuanto = f"hay {pesos(abs(c['diferencia']))} de diferencia" if abs(c["diferencia"]) > CENTAVO else "el total es el mismo, pero no los agentes"
            agregar("aviso", f"{c['titulo']}: {cuanto}", f"{distintos}{resto}.",
                    f"Se liquida con lo que informa {organismo} ({pesos(c['total_organismo'])}). "
                    + ("Falta contabilizar en Xubio." if c["diferencia"] < -CENTAVO else f"Lo que está solo en Xubio no se descuenta hasta que {organismo} lo informe." if c["diferencia"] > CENTAVO else ""))
        else:
            agregar("ok", f"{c['titulo']}: Xubio y {organismo} coinciden ({pesos(c['total_organismo'])})")

    for nombre, asiento in zip(("IIBB", "IVA"), asientos):
        if asiento["balancea"]:
            agregar("ok", f"El asiento de {nombre} balancea")
        else:
            agregar("error", f"El asiento de {nombre} no balancea", f"Debe {pesos(asiento['debe'])}, haber {pesos(asiento['haber'])}.", "Revisá los saldos y ajustes cargados a mano.")
    return sorted(salida, key=lambda c: ("error", "aviso", "ok").index(c["nivel"]))


CRUCES = [
    (901, "percepcion", "Percepciones CABA (AGIP)"), (901, "retencion", "Retenciones CABA (AGIP)"),
    (902, "percepcion", "Percepciones Buenos Aires (ARBA)"), (902, "retencion", "Retenciones Buenos Aires (ARBA)"),
    (901, "recaudacion", "Recaudaciones bancarias CABA (SIRCREB)"), (902, "recaudacion", "Recaudaciones bancarias Buenos Aires (ARBA)"),
    ("IVA", "percepcion", "Percepciones de IVA (ARCA)"), ("IVA", "retencion", "Retenciones de IVA (ARCA)"),
]


def _cruces_sircar(liq: dict) -> list[tuple]:
    """Las demás provincias se comparan con SIRCAR, si está cargado."""
    cargadas = {a["clase"] for a in liq.get("archivos", [])}
    return [(int(j["codigo"]), tipo, f"{titulo} {JURISDICCIONES[int(j['codigo'])]} (SIRCAR)") for j in liq["jurisdicciones"] if 903 <= int(j["codigo"]) <= 923
            for clase, tipo, titulo in (("sircar_per", "percepcion", "Percepciones"), ("sircar_ret", "retencion", "Retenciones")) if clase in cargadas]


def es_monotributista(liq: dict) -> bool:
    return liq.get("categoria") == "mono"


def calcular(liq: dict) -> dict:
    ventas = _totales_libro(liq["comprobantes"]["ventas"])
    compras = _totales_libro(liq["comprobantes"]["compras"])
    creditos = _creditos(liq["movimientos"])
    # El monotributista no discrimina IVA: su base es el total facturado.
    base = ventas["total"] if es_monotributista(liq) else ventas["neto"]
    iibb = _iibb(liq, base, creditos)
    iva = _iva(liq, ventas, compras, creditos)
    asiento_iibb, asiento_iva = _asiento_iibb(iibb), _asiento_iva(iva, compras)
    # Sin el informe de Xubio no hay contra qué cruzar: no se avisa que «falta» todo.
    hay_xubio = any(a["clase"] == "xubio_retper" for a in liq.get("archivos", []))
    cruces = [c for c in (_cruce(liq["movimientos"], *x) for x in CRUCES + _cruces_sircar(liq)) if c] if hay_xubio else []
    return {
        "base": base, "ventas": ventas, "compras": compras, "iibb": iibb, "iva": iva,
        "asiento_iibb": asiento_iibb, "asiento_iva": asiento_iva, "cruces": cruces,
        "faltan": faltantes(liq),
        "controles": _controles(liq, ventas, iibb, [asiento_iibb, asiento_iva], cruces),
    }
