"""Las hojas de detalle del FO 04-03, con la forma de la planilla del estudio.

Ventas, Compras, Per IIBB, Ret IIBB, Sircreb y Ret y Per AFIP. En las de retenciones y
percepciones va lo contabilizado en Xubio de un lado y lo que informó el organismo del otro,
y la columna «Control» dice, renglón por renglón, si está en los dos.

Cada bloque guarda el lugar que tiene en la planilla; si hay más renglones, lo de abajo se corre.
"""

from __future__ import annotations

import io
from datetime import date

from openpyxl.utils import column_index_from_string, get_column_letter

from .borrador import _COLUMNAS_LIBRO, Hoja, _libro, _sig
from .calculo import JURISDICCIONES, codigo_provincia, es_monotributista, nuevas, presentes, provincias_de_ventas, se_toma
from .lectores import fecha, normalizar, numero

XUBIO = ["Fecha", "Cuenta", "Concepto", "Comprobante", "Fecha Retención", "Comprobante Retención", "Organización", "CUIT", "Modo",
         "Base Imponible", "Importe"]
AGIP_PER = ["CUIT", "N° Ader", "Razon Social", "N° Certificado", "Norma", "Fecha Percepcion", "Tipo Comprobante", "N° Comprobante",
            "Fecha Comprobante", "Monto Percibido", "Base Calculo"]
AGIP_RET = ["CUIT", "N° Ader", "Razon Social", "N° Certificado", "Norma", "Fecha Retencion", "Tipo Comprobante", "N° Comprobante",
            "Fecha Comprobante", "Monto Retenido", "Base Calculo"]
ARCA = ["CUIT Agente Ret./Perc.", "Denominación o Razón Social", "Impuesto", "Descripción Impuesto", "Régimen", "Descripción Régimen",
        "Fecha Ret./Perc.", "Número Certificado", "Descripción Operación", "Importe Ret./Perc.", "Número Comprobante", "Fecha Comprobante",
        "Descripción Comprobante", "Fecha Registración DJ Ag.Ret."]
SIRCAR_PER = ["CUIT", "Agente", "Mes", "Año", "DDJJ", "Rect", "Comprobante", "Tipo Comprobante", "Letra", "Régimen", "Monto Sujeto", "Alícuota",
              "Monto Percibido", "Fecha Percepción"]
SIRCAR_RET = [t for t in SIRCAR_PER[:12] if t != "Letra"] + ["Monto Retenido", "Fecha Retención"]
_TIPO = {"percepcion": "Percepción", "retencion": "Retención", "recaudacion": "Recaudación"}


def _guiones(c: str) -> str:
    return f"{c[:2]}-{c[2:10]}-{c[10:]}" if len(c or "") == 11 else c or ""


def _encabezado(h: Hoja, desde: str, hasta: str, norma: str) -> None:
    h.poner("A1", None, "lcaja", hasta="B3")
    h.poner(f"{desde}1", "Papeles de trabajo de Liquidación de IVA e IIBB", "ltitulo", hasta=f"{hasta}3")
    for i, t in enumerate(("FO 04-03", "Rev 0", "Emisión 07/06/2022"), start=1):
        h.poner(f"{norma}{i}", t, "lnorma")


# --- Ventas y Compras --------------------------------------------------------------------


def _hoja_libro(nombre: str, quien: str, filas: list[dict]) -> tuple[Hoja, int, dict[str, str]]:
    h, t = _libro(nombre, quien, [{**f, "cuit": _guiones(f["cuit"])} for f in filas])
    h.ocultas, h.letra = set(), 10
    refs = {"total": f"'{nombre}'!V{t}"}
    for a, c in _COLUMNAS_LIBRO:
        refs[f"neto {a}"], refs[f"iva {a}"] = f"'{nombre}'!{c}{t}", f"'{nombre}'!{_sig(c)}{t}"
    return h, t, refs


def _usadas(filas: list[dict], siempre: tuple[str, ...]) -> list[tuple[str, str]]:
    return [(a, c) for a, c in _COLUMNAS_LIBRO if a in siempre or any(f["neto"].get(a) or f["iva"].get(a) for f in filas)]


def ventas(liq: dict, mes: str) -> tuple[Hoja, dict[str, str]]:
    filas = liq["comprobantes"]["ventas"]
    h, t, refs = _hoja_libro(f"Ventas {mes}", "Cliente", filas)
    alicuotas = _usadas(filas, ("21", "10.5"))
    cols = [_sig("H", i) for i in range(len(alicuotas))]
    tot = _sig(cols[-1])
    r = t + 2
    ri, cf, ng, dev, con = r + 1, r + 5, r + 9, r + 11, r + 15
    h.poner(f"{tot}{r}", "Totales", "centro")
    for fila, rotulos in ((ri, ("Ventas RI", "IVA", "Total:")), (cf, ("Ventas CF", "IVA", "Total:")), (ng, ("Ventas NG",)),
                          (dev, ("Restituc DF", "IVA", "Total:")), (con, ("control", "Neto", "IVA", "NoGr"))):
        for i, rotulo in enumerate(rotulos):
            h.poner(f"G{fila + i}", rotulo)
    cond = f"F6:F{t - 2}"
    for (a, libro), c in zip(alicuotas, cols):
        h.poner(f"{c}{r}", float(a) / 100, "centro", "pct")
        for i, col in enumerate((libro, _sig(libro))):
            h.poner(f"{c}{cf + i}", f'=SUMIFS({col}6:{col}{t - 2},{cond},"Consumidor Final")', formato="dos")
            h.poner(f"{c}{ri + i}", f"={col}{t}-{c}{cf + i}-{c}{dev + i}", formato="dos")
            # Como en la planilla, la restitución se escribe a mano: las notas de crédito ya restan en las ventas.
            h.poner(f"{c}{dev + i}", None, formato="dos")
            h.poner(f"{c}{con + 1 + i}", f"={c}{ri + i}+{c}{cf + i}+{c}{dev + i}", formato="dos")
        for fila in (ri, cf, dev):
            h.poner(f"{c}{fila + 2}", f"=SUM({c}{fila}:{c}{fila + 1})", "suma", "dos")
        h.poner(f"{c}{con + 4}", f"=SUM({c}{con + 1}:{c}{con + 2})", "suma", "dos")
    for fila in (ri, ri + 1, ri + 2, cf, cf + 1, cf + 2, dev, dev + 1, dev + 2, con + 1, con + 2):
        h.poner(f"{tot}{fila}", f"=SUM({cols[0]}{fila}:{cols[-1]}{fila})", "suma" if fila in (ri + 2, cf + 2, dev + 2) else "", "dos")
    h.poner(f"{tot}{ng}", f"=U{t}", formato="dos")
    h.poner(f"{tot}{con + 3}", f"={tot}{ng}", formato="dos")
    h.poner(f"{tot}{con + 4}", f"=SUM({tot}{con + 1}:{tot}{con + 3})", "suma", "dos")
    if nuevas(liq):
        # La provincia de cada venta: de acá sale la base de una jurisdicción nueva.
        h.poner("W5", "Provincia", "cab2")
        h.anchos.append(26)
        for f, provincia in enumerate(provincias_de_ventas(liq), start=6):
            h.poner(f"W{f}", JURISDICCIONES.get(codigo_provincia(provincia), provincia) or None, texto=True)
        columnas = ["V"] if es_monotributista(liq) else [c for _, c in alicuotas]
        for codigo in nuevas(liq):
            refs[f"provincia {codigo}"] = "+".join(
                f"SUMIFS('{h.nombre}'!{c}6:{c}{t - 2},'{h.nombre}'!W6:W{t - 2},\"{JURISDICCIONES[codigo]}\")" for c in columnas)
    return h, refs


def compras(liq: dict, mes: str) -> tuple[Hoja, dict[str, str]]:
    filas = liq["comprobantes"]["compras"]
    h, t, refs = _hoja_libro(f"Compras {mes}", "Proveedor", filas)
    orden = {"10.5": 0, "21": 1, "27": 2}
    alicuotas = sorted(_usadas(filas, ("21", "10.5", "27")), key=lambda x: orden.get(x[0], 9))
    r = t + 2
    for col, texto in zip("IJKL", ("Compras", "Neto", "IVA", "Total")):
        h.poner(f"{col}{r}", texto, "centro" if col != "I" else "")
    fin = r + len(alicuotas) + 1
    rest = fin + 3
    for i, (a, col) in enumerate(alicuotas, start=r + 1):
        resta = [f"-{c}{rest}" if a == "21" else "" for c in "JK"]
        h.poner(f"I{i}", f"IVA CF {a.replace('.', ',')}%")
        h.poner(f"J{i}", f"={col}{t}{resta[0]}", formato="dos")
        h.poner(f"K{i}", f"={_sig(col)}{t}{resta[1]}", formato="dos")
        h.poner(f"L{i}", f"=J{i}+K{i}", formato="dos")
    for col in "JKL":
        h.poner(f"{col}{fin}", f"=SUM({col}{r + 1}:{col}{fin - 1})", "suma", "dos")
        h.poner(f"{col}{rest + 2}", f"={col}{fin}+{col}{rest}", "suma", "dos")
    for col, texto in zip("IJKL", ("Restituc CF", "Neto", "IVA", "Total")):
        h.poner(f"{col}{rest - 1}", texto, "centro" if col != "I" else "")
    h.poner(f"I{rest}", "Neto 21%")
    h.poner(f"J{rest}", None, formato="dos")
    h.poner(f"K{rest}", None, formato="dos")
    h.poner(f"L{rest}", f"=J{rest}+K{rest}", formato="dos")
    h.poner(f"I{rest + 2}", "Control")
    # Al costado: lo que no lleva crédito fiscal, hasta llegar al total del libro.
    for f, texto, formula in (
        (r, "*MT y B", f'=SUMIFS(U6:U{t - 2},C6:C{t - 2},"B-*")+SUMIFS(U6:U{t - 2},C6:C{t - 2},"C-*")'),
        (r + 1, "NoGr", f"=U{t}-V{r}"), (r + 2, "", f"=SUM(V{r}:V{r + 1})"),
        (r + 4, "Percepc", f"=Q{t}+R{t}+S{t}+T{t}"), (r + 6, "CONTROL", f"=L{rest + 2}+V{r + 2}+V{r + 4}"),
        (r + 7, "Diferencia", f"=ROUND(V{t}-V{r + 6},2)"),
    ):
        h.poner(f"U{f}", texto or None)
        h.poner(f"V{f}", formula, "suma" if f == r + 2 else "", "dos")
    return h, refs


# --- Renglones de retenciones y percepciones ---------------------------------------------


def _de_reserva(m: dict) -> dict:
    """Lo mínimo de cada columna, para un movimiento que no guardó el renglón completo de su archivo."""
    cuando, quien, cual, plata = m["fecha"], m["nombre"], m["numero"], m["importe"]
    if m["origen"] == "xubio":
        tipo = _TIPO[m["tipo"]]
        que = ("IVA" if m["tipo"] == "percepcion" else f"IVA ({tipo})") if m["impuesto"] == "IVA" \
            else f"Ingresos Brutos {JURISDICCIONES.get(m['impuesto'], m['impuesto'])} ({tipo})"
        return {"fecha": cuando, "cuenta": f"{tipo} de IVA Sufrida" if m["impuesto"] == "IVA" else f"{tipo} Ingresos Brutos Sufrida",
                "concepto": que, "comprobante": cual, "organizacion": quien, "modo": "Sufrida", "importe": plata}
    if m["impuesto"] == "IVA":
        return {"denominacion o razon social": quien, "impuesto": 216 if m["clase"] == "arca_sire" else 767, "fecha ret./perc.": cuando,
                "descripcion operacion": "PERCEPCION" if m["tipo"] == "percepcion" else "RETENCION", "importe ret./perc.": plata, "numero comprobante": cual}
    return {"agente": quien, "comprobante": cual, "fecha percepcion": cuando, "fecha retencion": cuando, "monto percibido": plata, "monto retenido": plata,
            "mes": cuando[5:7], "ano": cuando[:4]} if m["clase"].startswith("sircar") else {
            "razon social": quien, "razonsocial": quien, "fecha percepcion": cuando, "fecha retencion": cuando, "fechapresentacion": cuando,
            "n° comprobante": cual, "cbu": cual, "monto percibido": plata, "monto retenido": plata, "imprecaudporjuris": plata}


_PLATA = ("importe", "monto", "base", "imprecaud")


def _tabla(h: Hoja, col: str, fila: int, titulos: list[str], movimientos: list[dict], vacio: str) -> None:
    """Los títulos en `fila` y, abajo, un renglón por movimiento."""
    for i, t in enumerate(titulos):
        h.poner(f"{_sig(col, i)}{fila}", t, "lcab")
    if not movimientos:
        h.poner(f"{col}{fila + 1}", vacio)
    for r, m in enumerate(movimientos, start=fila + 1):
        datos = _de_reserva(m) | {k: v for k, v in (m.get("datos") or {}).items() if v not in (None, "")}
        for i, t in enumerate(titulos):
            k = normalizar(t)
            v = _guiones(m["cuit"]) if k.startswith("cuit") else datos.get(k)
            if v in (None, ""):
                continue
            ref = f"{_sig(col, i)}{r}"
            if k.startswith("fecha") and fecha(v):
                h.poner(ref, date.fromisoformat(fecha(v)), formato="fecha")
            elif k.startswith(_PLATA) and numero(v) is not None:
                h.poner(ref, numero(v), formato="dos")
            else:
                entero = isinstance(v, (int, float)) and v == int(v)
                h.poner(ref, int(v) if entero else v, formato="cant" if entero else "", texto=isinstance(v, str))


def _pegado_de_arba(h: Hoja, col: str, fila: int, movimientos: list[dict], nombres: dict[str, str], vacio: str) -> None:
    """Lo que baja ARBA, en las columnas en que queda pegado en la planilla."""
    if not movimientos:
        h.poner(f"{col}{fila}", vacio)
    for r, m in enumerate(movimientos, start=fila):
        datos = m.get("datos") or {}
        punto, _, nro = m["numero"].rpartition("-")
        banco = m["tipo"] == "recaudacion"
        celdas = {0: _guiones(m["cuit"]), 2: datos.get("tipo"), 3: datos.get("letra"), 4: "00000" if banco else punto, 5: m["numero"] if banco else None,
                  6: "0" if banco else nro, 7: m["nombre"] or nombres.get(m["cuit"])}
        for i, v in celdas.items():
            if v not in (None, ""):
                h.poner(f"{_sig(col, i)}{r}", v, texto=True)
        if m["fecha"]:
            h.poner(f"{_sig(col)}{r}", date.fromisoformat(m["fecha"]), formato="fecha")
        h.poner(f"{_sig(col, 10)}{r}", m["importe"], formato="dos")


def _control(h: Hoja, col: str, filas: range, mio: tuple[str, str], otro: tuple[str, str, int, int], donde: str, falta: str = "No está en") -> None:
    """Busca cada renglón del otro lado: mismo agente y mismo importe, sin usar dos veces el mismo.

    Un banco puede estar en un solo renglón de un lado y en varios del otro: ahí se mira el total del agente.
    """
    (c, i), (oc, oi, o1, o2) = mio, otro
    if not filas:
        return
    f1, f2 = filas[0], filas[-1]
    de = f"${oc}${o1}:${oc}${o2}", f"${oi}${o1}:${oi}${o2}"
    for f in filas:
        van = f"COUNTIFS(${c}${f1}:{c}{f},{c}{f},${i}${f1}:{i}{f},{i}{f})"
        estan = f"COUNTIFS({de[0]},{c}{f},{de[1]},{i}{f})"
        total = f"ABS(SUMIFS(${i}${f1}:${i}${f2},${c}${f1}:${c}${f2},{c}{f})-SUMIFS({de[1]},{de[0]},{c}{f}))"
        h.poner(f"{col}{f}", f'=IF({van}<={estan},{i}{f},IF({total}<0.015,"Coincide el total","{falta} {donde}"))', "control", "dos")


def _de(movimientos: list[dict], origen: str, tipo: str, impuesto=None, clases: tuple[str, ...] = ()) -> list[dict]:
    return [m for m in movimientos if m["origen"] == origen and m["tipo"] == tipo and (impuesto is None or m["impuesto"] == impuesto)
            and (not clases or m["clase"] in clases)]


def _total(h: Hoja, ref: str, desde: int, hasta: int, estilo: str = "lamarillo") -> None:
    col = ref.rstrip("0123456789")
    h.poner(ref, f"=SUM({col}{desde}:{col}{hasta})", estilo, "dos")


def percepciones_iibb(movs: list[dict], nombres: dict[str, str], refs: dict) -> Hoja:
    h = Hoja("Per IIBB", [12, 34, 38, 18, 14, 18, 40, 15, 10, 15, 16, 20, 6, 15, 10, 36, 18, 9, 16, 10, 18, 16, 16, 16, 20], letra=10)
    h.ocultas = {3, 6, 9, 10}  # las que la planilla tiene ocultas
    _encabezado(h, "D", "X", "Y")  # la C está oculta
    # --- CABA
    x, o = _de(movs, "xubio", "percepcion", 901), _de(movs, "organismo", "percepcion", 901)
    fin = max(35, 6 + len(x), 6 + len(o))
    h.poner("A5", "XUBIO", "lnegrita")
    h.poner("B5", "PERCEPCIONES CABA (AGIP)", "lnegrita")
    h.poner("N5", "DESCARGA AGIP", "lnegrita")
    _tabla(h, "A", 6, XUBIO, x, "Sin Percepciones")
    _tabla(h, "N", 6, AGIP_PER, o, "Sin Percepciones")
    h.poner("L6", "Control AGIP", "lcab")
    h.poner("Y6", "Control Xubio", "lcab")
    _control(h, "L", range(7, 7 + len(x)), ("H", "K"), ("N", "W", 7, fin), "AGIP")
    _control(h, "Y", range(7, 7 + len(o)), ("N", "W"), ("H", "K", 7, fin), "Xubio")
    t = fin + 4
    _diferencia(h, t, fin, 7, "W", "AGIP")
    h.poner(f"P{t}", f"=COUNTA(N7:N{fin})-{0 if o else 1}", "centro", "cant")
    refs["agip_per", 901] = f"'Per IIBB'!W{t}"
    # --- Buenos Aires
    x, o = _de(movs, "xubio", "percepcion", 902), _de(movs, "organismo", "percepcion", 902)
    cab = t + 11
    d1 = cab + 1
    fin = max(d1 + 9, d1 - 1 + len(x), d1 - 1 + len(o))
    h.poner(f"A{cab - 1}", "XUBIO", "lnegrita")
    h.poner(f"B{cab - 1}", "PERCEPCIONES PCIA BS AS (ARBA)", "lnegrita")
    h.poner(f"N{cab - 1}", "DESCARGA ARBA", "lnegrita")
    _tabla(h, "A", cab, XUBIO, x, "Sin Percepciones")
    for i, t_ in {0: "CUIT", 1: "Fecha", 2: "Tipo", 3: "Letra", 4: "Sucursal", 6: "Número", 7: "Agente", 10: "Importe"}.items():
        h.poner(f"{_sig('N', i)}{cab}", t_, "lcab")
    _pegado_de_arba(h, "N", d1, o, nombres, "Sin Percepciones")
    h.poner(f"L{cab}", "Control Arba", "lcab")
    h.poner(f"Y{cab}", "Control Xubio", "lcab")
    _control(h, "L", range(d1, d1 + len(x)), ("H", "K"), ("N", "X", d1, fin), "ARBA")
    _control(h, "Y", range(d1, d1 + len(o)), ("N", "X"), ("H", "K", d1, fin), "Xubio")
    t = fin + 1
    _diferencia(h, t, fin, d1, "X", "ARBA")
    refs["arba_per", 902] = f"'Per IIBB'!X{t}"
    _otras(h, t + 6, _de(movs, "xubio", "percepcion"), "PERCEPCIONES DE OTRAS JURISDICCIONES")
    _sircar(h, "N", t + 6, movs, "percepcion", refs)
    return h


def _diferencia(h: Hoja, t: int, fin: int, desde: int, col: str, organismo: str) -> None:
    """Al pie: lo de Xubio, menos lo del organismo, y la diferencia."""
    for i, texto in enumerate(("Total Xubio", f"Total {organismo}", "Diferencia")):
        h.poner(f"H{t + i}", texto, "lnegrita")
    _total(h, f"K{t}", desde, fin)
    _total(h, f"{col}{t}", desde, fin, "lverde")
    h.poner(f"K{t + 1}", f"=-{col}{t}", formato="dos")
    h.poner(f"K{t + 2}", f"=K{t}+K{t + 1}", "suma", "dos")


def _otras(h: Hoja, fila: int, movimientos: list[dict], titulo: str) -> int:
    """Lo que Xubio tiene de otras provincias. Devuelve la primera fila libre que queda abajo."""
    otras = [m for m in movimientos if m["impuesto"] not in (901, 902, "IVA")]
    if otras:
        h.poner(f"A{fila}", "XUBIO", "lnegrita")
        h.poner(f"B{fila}", titulo, "lnegrita")
        _tabla(h, "A", fila + 1, XUBIO, otras, "")
        _total(h, f"K{fila + 2 + len(otras)}", fila + 2, fila + 1 + len(otras))
        return fila + 5 + len(otras)
    return fila


def _sircar(h: Hoja, col: str, fila: int, movs: list[dict], tipo: str, refs: dict) -> None:
    """Lo que informa SIRCAR (SIFERE), un bloque por provincia, con el total que va a la liquidación."""
    clase, titulos = ("sircar_per", SIRCAR_PER) if tipo == "percepcion" else ("sircar_ret", SIRCAR_RET)
    suyos = _de(movs, "organismo", tipo, clases=(clase,))
    plata = _sig(col, next(i for i, t in enumerate(titulos) if t in ("Monto Percibido", "Monto Retenido")))
    if suyos:
        ultima = column_index_from_string(_sig(col, len(titulos) - 1))
        h.anchos += [16] * (ultima - len(h.anchos))
    for codigo in sorted({m["impuesto"] for m in suyos}):
        filas = [m for m in suyos if m["impuesto"] == codigo]
        h.poner(f"{col}{fila}", f"{codigo} - {JURISDICCIONES[codigo].upper()} - DESCARGA SIRCAR", "lnegrita")
        _tabla(h, col, fila + 1, titulos, filas, "")
        fin = fila + 1 + len(filas)
        _total(h, f"{plata}{fin + 1}", fila + 2, fin, "lverde")
        refs[clase, codigo] = f"'{h.nombre}'!{plata}{fin + 1}"
        fila = fin + 4


def retenciones_iibb(movs: list[dict], nombres: dict[str, str], refs: dict) -> Hoja:
    h = Hoja("Ret IIBB", [17, 34, 38, 18, 15, 21, 36, 18, 18, 16, 16, 20], letra=10)
    _encabezado(h, "C", "I", "J")
    for f in (1, 2, 3):
        h.poner(f"J{f}", h.celdas[f, 10].valor, "lnorma", hasta=f"K{f}")
    x1, x2 = (_de(movs, "xubio", "retencion", j) for j in (901, 902))
    o1, o2 = (_de(movs, "organismo", "retencion", j) for j in (901, 902))
    # Primero los lugares: los controles de arriba miran los bloques de abajo.
    f1 = max(11, 6 + len(x1))
    c2 = f1 + 5
    f2 = max(c2 + 4, c2 + len(x2))
    c3 = f2 + 6
    f3 = max(c3 + 3, c3 + len(o1))
    c4 = f3 + 3
    f4 = max(c4 + 4, c4 + len(o2))
    for cab, fin, x, titulo, total, otro, quien in (
        (6, f1, x1, "RETENCIONES CABA (AGIP)", "TOTAL 901", ("A", "J", c3 + 1, f3), "AGIP"),
        (c2, f2, x2, "RETENCIONES PROVINCIA DE BS AS (ARBA)", "TOTAL 902", ("A", "F", c4 + 1, f4), "ARBA"),
    ):
        h.poner(f"A{cab - 1}", "XUBIO", "lnegrita")
        h.poner(f"B{cab - 1}", titulo, "lnegrita")
        _tabla(h, "A", cab, XUBIO, x, "Sin Retenciones")
        h.poner(f"L{cab}", f"Control {quien}", "lcab")
        _control(h, "L", range(cab + 1, cab + 1 + len(x)), ("H", "K"), otro, quien)
        h.poner(f"J{fin + 1}", total, "lamarillo")
        _total(h, f"K{fin + 1}", cab + 1, fin)
    h.poner(f"A{c3 - 1}", "DESCARGA AGIP", "lnegrita")
    _tabla(h, "A", c3, AGIP_RET, o1, "Sin Retenciones")
    h.poner(f"L{c3}", "Control Xubio", "lcab")
    _control(h, "L", range(c3 + 1, c3 + 1 + len(o1)), ("A", "J"), ("H", "K", 7, f1), "Xubio")
    _total(h, f"J{f3 + 1}", c3 + 1, f3, "lverde")
    refs["agip_ret", 901] = f"'Ret IIBB'!J{f3 + 1}"
    for col, t in zip("ABCDEFG", ("DESCARGA ARBA", "Fecha", "Comprobante", "Agente", None, "Importe", "Control Xubio")):
        h.poner(f"{col}{c4}", t, "lcab")
    if not o2:
        h.poner(f"A{c4 + 1}", "Sin Retenciones")
    for r, m in enumerate(o2, start=c4 + 1):
        h.poner(f"A{r}", _guiones(m["cuit"]), texto=True)
        h.poner(f"B{r}", date.fromisoformat(m["fecha"]) if m["fecha"] else None, formato="fecha")
        h.poner(f"C{r}", m["numero"] or None, texto=True)
        h.poner(f"D{r}", m["nombre"] or nombres.get(m["cuit"]), texto=True)
        h.poner(f"F{r}", m["importe"], formato="dos")
    _control(h, "G", range(c4 + 1, c4 + 1 + len(o2)), ("A", "F"), ("H", "K", c2 + 1, f2), "Xubio")
    _total(h, f"F{f4 + 1}", c4 + 1, f4, "lverde")
    refs["arba_ret", 902] = f"'Ret IIBB'!F{f4 + 1}"
    _sircar(h, "A", _otras(h, f4 + 5, _de(movs, "xubio", "retencion"), "RETENCIONES DE OTRAS JURISDICCIONES"), movs, "retencion", refs)
    return h


_capturas: dict[tuple, tuple[bytes, int, int] | None] = {}


def captura_sircreb(liq: dict) -> tuple[bytes, int, int] | None:
    """(PNG, ancho, alto en pantalla) de la primera página del PDF de SIRCREB, recortada a lo escrito."""
    from . import almacen

    interno = next((a.get("original") for a in liq.get("archivos", []) if a["clase"] == "sircreb"), None)
    if not interno or not interno.lower().endswith(".pdf"):
        return None
    clave = (liq.get("id"), interno)
    if clave not in _capturas:
        _capturas[clave] = None
        archivo = almacen.original(liq, "sircreb")
        if archivo:
            import pypdfium2
            from PIL import ImageOps

            try:
                imagen = pypdfium2.PdfDocument(archivo[1])[0].render(scale=2).to_pil().convert("RGB")
            except Exception:  # noqa: BLE001 - un PDF que no se puede dibujar: la hoja sale sin la imagen
                imagen = None
            if imagen:
                imagen = _recortar(imagen)
                salida = io.BytesIO()
                imagen.save(salida, "PNG", optimize=True)
                ancho = 742  # el ancho con que está pegada en la planilla del estudio
                _capturas[clave] = (salida.getvalue(), ancho, round(imagen.height * ancho / imagen.width))
    return _capturas[clave]


def _recortar(imagen):
    """Solo lo necesario: desde el logo hasta lo último escrito antes del pie de página (usuario, fecha y página)."""
    from PIL import ImageOps

    tinta = ImageOps.invert(imagen.convert("L")).point(lambda x: 255 if x > 24 else 0)
    ancho, alto = tinta.size
    con_tinta = [tinta.crop((0, y, ancho, y + 1)).getbbox() is not None for y in range(alto)]
    arriba = next((y for y, si in enumerate(con_tinta) if si), 0)
    abajo, blanco = arriba, 0
    for y in range(arriba, alto):
        if con_tinta[y]:
            abajo, blanco = y, 0
        else:
            blanco += 1
            if blanco > 150:  # un hueco así de grande separa el pie del contenido
                break
    caja = tinta.crop((0, arriba, ancho, abajo + 1)).getbbox() or (0, 0, ancho, abajo - arriba)
    margen = 14
    return imagen.crop((max(caja[0] - margen, 0), max(arriba - margen, 0), min(caja[2] + margen, ancho), min(abajo + margen, alto)))


AGIP_BANCO = ["cuit", "razonSocial", "fechaPresentacion", "importeCR", "importeRecaudado", "coeficienteJurisdiccion", "impRecaudPorJuris",
              "tipoCuenta", "CBU"]


def recaudaciones(liq: dict, refs: dict) -> Hoja:
    """Como la hoja «Sircreb» del estudio: arriba Xubio y la descarga de AGIP (CABA), abajo Xubio y lo que
    informa ARBA (Buenos Aires). Debajo, la pantalla de SIFERE «Retenciones y coeficientes» y, a su
    derecha, lo retenido por jurisdicción, que es lo que va a la liquidación."""
    movs = liq["movimientos"]
    nombres = {m["cuit"]: m["nombre"] for m in movs if m["nombre"] and m["cuit"]}
    h = Hoja("Sircreb", [16.14, 10.43, 6.43, 8.43, 11.57, 14.14, 20.14, 11.14, 4.86, 5.43, 13.14, 7, 10, 5.86, 38.14, 15.57, 10.14, 16,
                         18.57, 16.43, 9.43, 17.14, 10.14, 8.43, 10], letra=10)
    _encabezado(h, "C", "U", "V")

    def de_xubio(cab: int, fin: int, codigo: int) -> None:
        x = _de(movs, "xubio", "recaudacion", codigo)
        h.poner(f"A{cab}", "Jurisdicc", "lcab")
        _tabla(h, "B", cab, XUBIO, x, "")
        for r in range(cab + 1, cab + 1 + len(x)):
            h.poner(f"A{r}", codigo, formato="cant")
        if not x:
            h.poner(f"A{cab + 1}", "Sin Recaudaciones")
        h.poner(f"K{fin + 1}", f"TOTAL {codigo}", "lamarillo")
        _total(h, f"L{fin + 1}", cab + 1, fin)

    # --- Arriba: CABA en Xubio y la descarga de AGIP (renglón por banco)
    agip = [m for m in _de(movs, "organismo", "recaudacion", 901, ("sircreb",)) if m["cuit"]]
    fin = max(11, 6 + len(_de(movs, "xubio", "recaudacion", 901)), 6 + len(agip))
    h.poner("A5", "XUBIO", "lnegrita")
    h.poner("B5", "RECAUDACIONES BANCARIAS", "lnegrita")
    de_xubio(6, fin, 901)
    h.poner("N5", "AGIP", "lnegrita")
    h.poner("O5", "RECAUDACIONES BANCARIAS DESCARGA", "lnegrita")
    _tabla(h, "N", 6, AGIP_BANCO, agip, "Sin Recaudaciones")
    h.poner(f"S{fin + 1}", "TOTAL 901", "lamarillo")
    _total(h, f"T{fin + 1}", 7, fin)

    # --- Abajo: Buenos Aires en Xubio y lo que informa ARBA, pegado sin títulos
    arba = _de(movs, "organismo", "recaudacion", 902, ("arba_banc",))
    cab = fin + 4
    fin = max(cab + 2, cab + len(arba), cab + len(_de(movs, "xubio", "recaudacion", 902)))
    de_xubio(cab, fin, 902)
    h.poner(f"N{cab}", "ARBA", "lnegrita")
    h.poner(f"O{cab}", "RECAUDACIONES BANCARIAS DESCARGA", "lnegrita")
    _pegado_de_arba(h, "N", cab + 1, arba, nombres, "Sin Recaudaciones")
    t = fin + 1
    h.poner(f"W{t}", "TOTAL 902", "lamarillo")
    _total(h, f"X{t}", cab + 1, fin)
    refs["arba_banc", 902] = f"Sircreb!X{t}"

    # --- La pantalla de SIFERE y, a la derecha, lo retenido por jurisdicción
    clases = presentes(movs)
    tomados = [m for m in movs if m["tipo"] == "recaudacion" and m["origen"] == "organismo" and se_toma(m, clases)]
    banco = [m for m in tomados if m["clase"] in ("sircreb", "arba_banc")]
    tarjeta = [m for m in tomados if m["clase"] not in ("sircreb", "arba_banc")]
    codigos = sorted({int(j["codigo"]) for j in liq["jurisdicciones"]} | {m["impuesto"] for m in tomados if isinstance(m["impuesto"], int)})
    f = t + 10
    imagen = captura_sircreb(liq)
    if imagen:
        datos, ancho, alto = imagen
        h.poner(f"B{f}", None, hasta=f"K{f + -(-alto // 17) - 1}")
        h.imagenes[f"B{f}"] = (datos, ancho, alto)
        h.corrimientos[f"B{f}"] = (15, 0)
    else:
        h.poner(f"B{f}", "Falta el PDF de SIRCREB: el bot de ARCA lo baja de SIFERE (Deducciones, SIRCREB, Retenciones y coeficientes).")
    # Con SIRTAC, la tarjeta sale de la hoja «Sirtac» y la columna R junta las dos: es lo que va a la Liq.
    con_sirtac = tiene_sirtac(liq)
    titulos = ["Jurisdicción", "SIRCREB", "SIRTAC", "SIRCREB y SIRTAC"] if con_sirtac else ["Jurisdicción", "Monto retenido"]
    for i, titulo in enumerate(titulos):
        h.poner(f"{_sig('O', i)}{f}", titulo, "lcab")
    for r, codigo in enumerate(codigos, start=f + 1):
        h.poner(f"O{r}", f"{codigo} - {JURISDICCIONES.get(codigo, '')}")
        h.poner(f"P{r}", round(sum(m["importe"] for m in banco if m["impuesto"] == codigo), 2), formato="dos")
        if con_sirtac:
            h.poner(f"Q{r}", f"={refs['sirtac', codigo]}", formato="dos")
            h.poner(f"R{r}", f"=P{r}+Q{r}", formato="dos")
            refs["recaudacion", codigo] = f"Sircreb!R{r}"
        else:
            refs["recaudacion", codigo] = f"Sircreb!P{r}"
    total = f + 1 + len(codigos)
    h.poner(f"O{total}", "Total", "lamarillo")
    for col in "PQR"[: len(titulos) - 1]:
        _total(h, f"{col}{total}", f + 1, total - 1)
    h.marcos.append(f"O{f}:{_sig('O', len(titulos) - 1)}{total}")
    return h


_NOMBRES_SIFERE = {901: "Ciudad Autónoma de Buenos Aires"}


def tiene_sirtac(liq: dict) -> bool:
    """Si el Excel lleva la hoja «Sirtac»: lo dice el cliente, o hay retenciones de tarjetas cargadas."""
    return bool(liq.get("sirtac")) or any(m["clase"] in ("sirtac", "arba_tarj") and m["origen"] == "organismo" for m in liq["movimientos"])


def sirtac(liq: dict, refs: dict) -> Hoja:
    """Las retenciones de tarjetas (SIRTAC) como las muestra SIFERE: el monto distribuido a cada jurisdicción."""
    movs = liq["movimientos"]
    clases = presentes(movs)
    tarjeta = [m for m in movs if m["tipo"] == "recaudacion" and m["origen"] == "organismo" and m["clase"] in ("sirtac", "arba_tarj")
               and se_toma(m, clases)]
    h = Hoja("Sirtac", [44, 20, 16, 24, 24, 24, 24, 14], letra=10)
    _encabezado(h, "C", "G", "H")
    mes = f"{liq['periodo'][5:]}/{liq['periodo'][:4]}"
    h.poner("A5", f"SIFERE - SIRTAC - INCLUSIONES Y RETENCIONES - {mes}", "lnegrita", hasta="B5")
    h.poner("A6", "Monto distribuido", "stcab", hasta="B6")
    h.poner("A7", "Total", "sttotal")
    h.poner("B7", "=SUM(B8:B31)", "sttotal", "pesos")
    for i, codigo in enumerate(range(901, 925)):
        r = 8 + i
        estilo = "stpar" if i % 2 else "stfila"
        h.poner(f"A{r}", f"{codigo} - {_NOMBRES_SIFERE.get(codigo, JURISDICCIONES.get(codigo, ''))}", estilo)
        h.poner(f"B{r}", round(sum(m["importe"] for m in tarjeta if m["impuesto"] == codigo), 2), estilo, "pesos")
        refs["sirtac", codigo] = f"Sirtac!B{r}"
    if not tarjeta and not any(a["clase"] == "sirtac" for a in liq.get("archivos", [])):
        h.poner("A33", "Falta lo de SIRTAC: el bot de ARCA lo baja de SIFERE (Deducciones, SIRTAC, Inclusiones y Retenciones, «Ver Retenciones»).", hasta="E33")
    elif not any(m["clase"] == "sirtac" for m in tarjeta):
        h.poner("A33", "Sale de lo que informa ARBA de tarjetas: no está lo de SIRTAC de SIFERE.", hasta="E33")
    return h


def iva(movs: list[dict], mes: str, refs: dict) -> Hoja:
    h = Hoja("Ret y Per AFIP", [17, 38, 34, 30, 15, 30, 34, 18, 18, 17, 18, 20, 24, 18, 20], letra=10)
    _encabezado(h, "C", "K", "L")
    per, ret = (_de(movs, "organismo", t, "IVA") for t in ("percepcion", "retencion"))
    xper, xret = (_de(movs, "xubio", t, "IVA") for t in ("percepcion", "retencion"))
    f1 = max(18, 7 + len(per))  # último renglón de cada bloque
    c2 = f1 + 3
    f2 = c2 + max(1, len(ret))
    c3 = f2 + 5
    f3 = max(c3 + 7, c3 + len(xper))
    c4 = f3 + 6
    f4 = c4 + max(1, len(xret))
    h.poner("A5", "AFIP", "gris")
    h.poner(f"A{c3 - 2}", "XUBIO", "gris")
    for cab, fin, titulo, filas, vacio, otro, tipo in (
        (7, f1, "Percepciones", per, "Sin percepciones.", ("H", "K", c3 + 1, f3), "percepcion"),
        (c2, f2, "Retenciones", ret, "Sin retenciones.", ("H", "K", c4 + 1, f4), "retencion"),
    ):
        h.poner(f"A{cab - 1}", f"{titulo} {mes}", "lnegrita")
        _tabla(h, "A", cab, ARCA, filas, vacio)
        h.poner(f"O{cab}", "Control Xubio", "lcab")
        _control(h, "O", range(cab + 1, cab + 1 + len(filas)), ("A", "J"), otro, "Xubio")
        _total(h, f"J{fin + 1}", cab + 1, fin, "lverde")
        refs["IVA", tipo] = f"'Ret y Per AFIP'!J{fin + 1}"
    for cab, fin, titulo, filas, otro, suyo in (
        (c3, f3, "Percepciones", xper, ("A", "J", 8, f1), f1 + 1),
        (c4, f4, "Retenciones", xret, ("A", "J", c2 + 1, f2), f2 + 1),
    ):
        h.poner(f"A{cab - 1}", f"{titulo} IVA {mes}:", "lnegrita")
        _tabla(h, "A", cab, XUBIO, filas, f"Sin {titulo.lower()}.")
        h.poner(f"L{cab}", "Control ARCA", "lcab")
        _control(h, "L", range(cab + 1, cab + 1 + len(filas)), ("H", "K"), otro, "ARCA")
        h.poner(f"J{fin + 1}", "Total Xubio", "lnegrita")
        _total(h, f"K{fin + 1}", cab + 1, fin, "lverde")
        h.poner(f"J{fin + 2}", "Diferencia", "lnegrita")
        h.poner(f"K{fin + 2}", f"=J{suyo}-K{fin + 1}", formato="dos")
    return h


def armar(liq: dict) -> tuple[list[Hoja], dict, dict, object]:
    """(hojas, totales de ventas, totales de compras, sumar): lo que necesita la hoja «Liq» para sus fórmulas."""
    mes = liq["periodo"][5:] + liq["periodo"][:4]
    movs = liq["movimientos"]
    nombres = {m["cuit"]: m["nombre"] for m in movs if m["nombre"] and m["cuit"]}
    hoja_v, refs_v = ventas(liq, mes)
    hoja_c, refs_c = compras(liq, mes)
    refs: dict = {}
    # La de SIRTAC va antes, aunque quede detrás de Sircreb: Sircreb toma sus montos.
    hoja_sirtac = sirtac(liq, refs) if tiene_sirtac(liq) else None
    detalle = [percepciones_iibb(movs, nombres, refs), retenciones_iibb(movs, nombres, refs), recaudaciones(liq, refs),
               *([hoja_sirtac] if hoja_sirtac else []), iva(movs, f"{mes[:2]}/{mes[2:]}", refs)]
    clases = presentes(movs)
    siempre = {(901, "percepcion"): "agip_per", (901, "retencion"): "agip_ret", (902, "percepcion"): "arba_per", (902, "retencion"): "arba_ret"}

    def sumar(impuesto, tipo: str) -> str:
        if impuesto == "IVA":
            return refs["IVA", tipo]
        if (impuesto, tipo) in siempre:
            return refs[siempre[impuesto, tipo], impuesto]
        if tipo == "recaudacion":
            return refs.get(("recaudacion", impuesto), "0")
        usadas = dict.fromkeys(m["clase"] for m in movs if m["impuesto"] == impuesto and m["tipo"] == tipo and se_toma(m, clases))
        return "+".join(refs[c, impuesto] for c in usadas) or (refs["arba_banc", 902] if impuesto == 902 else "0")
    return [hoja_v, hoja_c, *detalle], refs_v, refs_c, sumar
