"""Arma el FO 04-03 en Excel, con la hoja «Liq» en las mismas celdas de siempre.

La hoja lleva fórmulas vivas que toman los totales de las hojas de detalle: se
puede revisar de dónde sale cada número y seguir trabajando sobre el archivo.
"""

from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .calculo import ALICUOTAS_IVA, JURISDICCIONES, MISMO_DINERO, TASA_DIARIA, dias_de_mora, es_monotributista
from .lectores import CLASES

NUMERO = '#,##0.00;[Red]-#,##0.00'
TITULO = Font(bold=True, size=12, color="14264A")
NEGRITA = Font(bold=True)
CABECERA = PatternFill("solid", start_color="DCE6F1")
CARGA = PatternFill("solid", start_color="FFFBE6")  # lo que se carga a mano
LINEA = Side(style="thin", color="C3CFE4")
BORDE = Border(left=LINEA, right=LINEA, top=LINEA, bottom=LINEA)

FILA_JURISDICCION = {901: 14, 902: 16, **{c: 17 + i for i, c in enumerate(range(903, 925))}}


def _dato(hoja, fila: int, columna: int, valor):
    """Escribe un dato leído: un nombre que empieza con «=» no entra como fórmula."""
    celda = hoja.cell(fila, columna, valor)
    if isinstance(valor, str):
        celda.data_type = "s"
    return celda


def _cabecera(hoja, fila: int, titulos: list[str], columna: int = 1) -> None:
    for i, t in enumerate(titulos):
        c = hoja.cell(fila, columna + i, t)
        c.font, c.fill, c.border = NEGRITA, CABECERA, BORDE
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _hoja_libro(wb: Workbook, nombre: str, filas: list[dict], quien: str) -> dict[str, str]:
    """Libro IVA. Devuelve la celda del total de cada alícuota: {"neto 21": "'Ventas'!G40"}."""
    hoja = wb.create_sheet(nombre)
    titulos = ["Fecha", "Tipo", "Comprobante", quien, "CUIT", "Condición IVA"]
    for a in ALICUOTAS_IVA:
        titulos += [f"Neto gravado {a}%", f"IVA {a}%"]
    otros = [("retencion_iva", "Retención IVA"), ("percepcion_iva", "Percepción IVA"), ("percepcion_iibb", "Percepción IIBB"),
             ("internos", "Impuestos internos"), ("no_gravado", "No gravado exento"), ("total", "Total")]
    titulos += [t for _, t in otros]
    _cabecera(hoja, 1, titulos)
    for i, f in enumerate(filas, start=2):
        valores = [date.fromisoformat(f["fecha"]), f["tipo"], f["numero"], f["nombre"], f["cuit"], f["condicion"]]
        for a in ALICUOTAS_IVA:
            valores += [f["neto"].get(a, 0), f["iva"].get(a, 0)]
        valores += [f[k] for k, _ in otros]
        for c, v in enumerate(valores, start=1):
            celda = _dato(hoja, i, c, v)
            if c > 6:
                celda.number_format = NUMERO
        hoja.cell(i, 1).number_format = "dd/mm/yyyy"
    total = len(filas) + 3
    hoja.cell(total, 1, "TOTAL").font = NEGRITA
    for c in range(7, len(titulos) + 1):
        letra = get_column_letter(c)
        celda = hoja.cell(total, c, f"=SUM({letra}2:{letra}{max(total - 2, 2)})")
        celda.font, celda.number_format = NEGRITA, NUMERO
    for c in range(1, len(titulos) + 1):
        hoja.column_dimensions[get_column_letter(c)].width = 38 if c == 4 else 16
    hoja.freeze_panes = "A2"
    refs = {"total": f"'{nombre}'!{get_column_letter(len(titulos))}{total}"}
    for i, a in enumerate(ALICUOTAS_IVA):
        refs[f"neto {a}"] = f"'{nombre}'!{get_column_letter(7 + 2 * i)}{total}"
        refs[f"iva {a}"] = f"'{nombre}'!{get_column_letter(8 + 2 * i)}{total}"
    return refs


def _hoja_movimientos(wb: Workbook, liq: dict) -> None:
    hoja = wb.create_sheet("Ret y Per")
    _cabecera(hoja, 1, ["Origen", "Impuesto", "Tipo", "Fecha", "CUIT", "Nombre", "Comprobante", "Importe", "Archivo", "Se toma"])
    clases = {m["clase"] for m in liq["movimientos"]}
    for i, m in enumerate(liq["movimientos"], start=2):
        repetida = m["impuesto"] == 902 and MISMO_DINERO.get(m["clase"]) in clases
        toma = "SI" if m["origen"] == "organismo" and not repetida else "NO"
        valores = [m["origen"].capitalize(), m["impuesto"], m["tipo"], date.fromisoformat(m["fecha"]) if m["fecha"] else "",
                   m["cuit"], m["nombre"], m["numero"], m["importe"], CLASES.get(m["clase"], m["clase"]), toma]
        for c, v in enumerate(valores, start=1):
            _dato(hoja, i, c, v)
        hoja.cell(i, 4).number_format = "dd/mm/yyyy"
        hoja.cell(i, 8).number_format = NUMERO
    for c, ancho in enumerate((12, 10, 14, 12, 14, 44, 24, 16, 40, 9), start=1):
        hoja.column_dimensions[get_column_letter(c)].width = ancho
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = f"A1:J{max(len(liq['movimientos']) + 1, 2)}"


def _suma(impuesto, tipo: str) -> str:
    criterio = f'"{impuesto}"' if impuesto == "IVA" else impuesto
    return f"SUMIFS('Ret y Per'!$H:$H,'Ret y Per'!$B:$B,{criterio},'Ret y Per'!$C:$C,\"{tipo}\",'Ret y Per'!$J:$J,\"SI\")"


def _hoja_liq(wb: Workbook, liq: dict, ventas: dict, compras: dict) -> None:
    mes = liq["periodo"][5:] + liq["periodo"][:4]
    h = wb.active
    h.title = f"Liq {mes}"

    def poner(celda: str, valor, formato: str | None = None, fuente=None, relleno=None):
        c = h[celda]
        c.value = valor
        if formato:
            c.number_format = formato
        if fuente:
            c.font = fuente
        if relleno:
            c.fill = relleno

    poner("C1", "Papeles de trabajo de Liquidación de IVA e IIBB", fuente=Font(bold=True, size=14, color="14264A"))
    poner("P1", "FO 04-03", fuente=NEGRITA)
    anio, nro_mes = map(int, liq["periodo"].split("-"))
    mono = es_monotributista(liq)
    if mono:
        poner("C8", "Monotributista: base = columna Total de Ventas", fuente=Font(italic=True, color="7F7F7F"))
    for fila, titulo, valor, formato in (
        (4, "Cliente:", liq["cliente"], None), (5, "Cuit:", f"{liq['cuit'][:2]}-{liq['cuit'][2:10]}-{liq['cuit'][10:]}", None),
        (6, "Período:", date(anio, nro_mes, 1), "mm/yyyy"),
        (7, "Vencimiento:", date.fromisoformat(liq["vencimiento"]) if liq.get("vencimiento") else "", "dd/mm/yyyy"),
        (8, "BASE IMPONIBLE TOTAL", f"={ventas['total']}" if mono else "=" + "+".join(ventas[f"neto {a}"] for a in ALICUOTAS_IVA), NUMERO),
        (9, "IVA DF TOTAL", "=" + "+".join(ventas[f"iva {a}"] for a in ALICUOTAS_IVA), NUMERO),
        (10, "TOTAL DE VENTAS", "=B8" if mono else "=B8+B9", NUMERO),
    ):
        poner(f"A{fila}", titulo, fuente=NEGRITA)
        poner(f"B{fila}", valor, formato)
    h["B4"].data_type = "s"

    # --- IIBB
    poner("A12", "LIQUIDACIÓN IIBB", fuente=TITULO)
    _cabecera(h, 13, ["Jurisdicción", "COEFICIENTE", "IMPONIBLE", "AJUSTE DE BASE", "NETO", "IVA", "TOTAL", "ALICUOTA", "IMPUESTO",
                      "RETENCIONES", "PERCEPCIONES", "RECAUDAC BCRIA", "A PAGAR", "A FAVOR", "A FAVOR ANT", "ADICIONAL", "INTERÉS"])
    poner("P11", "Días de mora:")
    poner("Q11", dias_de_mora(liq), "0", relleno=CARGA)
    por_codigo = {int(j["codigo"]): j for j in liq["jurisdicciones"]}
    for codigo, r in FILA_JURISDICCION.items():
        j = por_codigo.get(codigo, {})
        poner(f"A{r}", f"{codigo}-{JURISDICCIONES[codigo].upper()}", fuente=NEGRITA)
        poner(f"B{r}", j.get("coeficiente", 0), "0.0000", relleno=CARGA)
        poner(f"C{r}", f"=ROUND($B$8*B{r},2)" + ("-C15" if codigo == 901 else ""), NUMERO)
        poner(f"D{r}", j.get("ajuste_base", 0), NUMERO, relleno=CARGA)
        poner(f"E{r}", f"=C{r}+D{r}", NUMERO)
        poner(f"H{r}", j.get("alicuota", 0) / 100, "0.00%", relleno=CARGA)
        poner(f"I{r}", f"=ROUND(H{r}*E{r},2)", NUMERO)
        poner(f"J{r}", "=" + _suma(codigo, "retencion"), NUMERO)
        poner(f"K{r}", "=" + _suma(codigo, "percepcion"), NUMERO)
        poner(f"L{r}", "=" + _suma(codigo, "recaudacion"), NUMERO)
        poner(f"P{r}", {918: f"=ROUND(I{r}*0.2,2)", 923: f"=ROUND(E{r}*0.005,2)"}.get(codigo, 0), NUMERO)
        # El saldo de CABA incluye el impuesto de la fila de transporte: es una sola declaración jurada.
        saldo = f"I{r}+P{r}{'+I15' if codigo == 901 else ''}-J{r}-K{r}-L{r}-O{r}"
        poner(f"M{r}", f"=MAX({saldo},0)", NUMERO)
        poner(f"N{r}", f"=MIN({saldo},0)", NUMERO)
        poner(f"O{r}", j.get("saldo_anterior", 0), NUMERO, relleno=CARGA)
        poner(f"Q{r}", f"=ROUND(M{r}*{TASA_DIARIA[codigo]}*$Q$11,2)", NUMERO)
    poner("A15", "901-CABA transporte automotor", fuente=NEGRITA)
    poner("C15", "=ROUND(A40*B14,2)", NUMERO)
    poner("E15", "=C15", NUMERO)
    poner("H15", liq["transporte"]["alicuota"] / 100, "0.00%", relleno=CARGA)
    poner("I15", "=ROUND(H15*E15,2)", NUMERO)
    for r in range(14, 39):
        poner(f"F{r}", f"=ROUND(E{r}*0.21,2)", NUMERO)
        poner(f"G{r}", f"=E{r}+F{r}", NUMERO)
    poner("A39", "Base de transporte (CM 492299) / Totales", fuente=NEGRITA)
    poner("A40", liq["transporte"]["base"], NUMERO, relleno=CARGA)
    for col in "BCDEFGIJKLMNOPQ":
        poner(f"{col}40", f"=SUM({col}14:{col}38)", "0.0000" if col == "B" else NUMERO, fuente=NEGRITA)
    for fila in h["A14:Q38"]:
        for c in fila:
            c.border = BORDE

    # --- IVA
    iva = liq["iva"]
    poner("A44", "LIQUIDACIÓN IVA", fuente=TITULO)
    _cabecera(h, 44, ["Total Neto", "IVA", "Total Bruto"], columna=4)
    poner("B45", "Débito Fiscal RI", fuente=NEGRITA)
    poner("B48", "Crédito Fiscal", fuente=NEGRITA)
    # 2,5 % y 5 % no tienen fila en la planilla: se suman con la de 10,5 % para que no se pierdan.
    grupos = {"10.5": ("10.5", "5", "2.5"), "21": ("21",), "27": ("27",)}
    for r, libro, a in ((45, ventas, "10.5"), (46, ventas, "21"), (48, compras, "21"), (49, compras, "10.5"), (50, compras, "27")):
        tomar = grupos[a] + (("27",) if r == 46 else ())
        poner(f"C{r}", float(a) / 100, "0.0%")
        poner(f"D{r}", "=" + "+".join(libro[f"neto {x}"] for x in tomar), NUMERO)
        poner(f"E{r}", "=" + "+".join(libro[f"iva {x}"] for x in tomar), NUMERO)
        poner(f"F{r}", f"=D{r}+E{r}", NUMERO)
    poner("E47", "=SUM(E45:E46)", NUMERO, NEGRITA)
    for r, col, rotulo, valor, manual in (
        (51, "D", "Ajuste", iva["ajuste_cf"], True), (52, "C", "Total IVA CF", "=SUM(E48:E51)", False),
        (53, "C", "Subtotal", "=E47-E52", False),
        (55, "B", "Ret./ Percep.", f"={_suma('IVA', 'percepcion')}+{_suma('IVA', 'retencion')}", False),
        (56, "D", "I párrafo", iva["saldo_tecnico"], True), (57, "D", "II párrafo", iva["saldo_libre"], True),
        (58, "D", "compensaciones", iva["compensaciones"], True),
        (60, "D", "I párrafo", "=E56-E53", False), (61, "D", "II párrafo", "=E57+E58+E55", False),
        (63, "B", "IVA a pagar", "=MAX(-(E61+MIN(E60,0)),0)", False),
        (64, "B", "Saldo técnico a favor (I párrafo)", "=MAX(E60,0)", False),
        (65, "B", "Libre disponibilidad (II párrafo)", "=MAX(E61+MIN(E60,0),0)", False),
    ):
        poner(f"{col}{r}", rotulo, fuente=NEGRITA)
        poner(f"E{r}", valor, NUMERO, NEGRITA if not manual else None, CARGA if manual else None)
    poner("B56", "Saldo a Favor Per. Ant.", fuente=NEGRITA)
    poner("B60", "Saldo final", fuente=NEGRITA)


def _asientos_con_formulas(h, liq: dict) -> None:
    """Los dos asientos, al costado de la liquidación de IVA como en la planilla."""
    filas = [(int(j["codigo"]), FILA_JURISDICCION[int(j["codigo"])]) for j in liq["jurisdicciones"]]

    def asiento(desde: int, titulo: str, renglones: list[tuple[str, str, str, str]]) -> int:
        h.cell(desde, 8, titulo).font = TITULO
        _cabecera(h, desde + 1, ["Cuenta", "Detalle", "", "", "Debe", "Haber"], columna=8)
        r = desde + 2
        for cuenta, detalle, debe, haber in renglones:
            h.cell(r, 8, cuenta)
            h.cell(r, 9, detalle)
            for col, v in ((12, debe), (13, haber)):
                if v:
                    h.cell(r, col, v).number_format = NUMERO
            r += 1
        h.cell(r, 9, "TOTAL").font = NEGRITA
        for col in "LM":
            h[f"{col}{r}"] = f"=SUM({col}{desde + 2}:{col}{r - 1})"
            h[f"{col}{r}"].font, h[f"{col}{r}"].number_format = NEGRITA, NUMERO
        return r + 3

    renglones = [("4,1,01,00", "INGRESOS BRUTOS", "=I40+P40", "")]
    for codigo, r in filas:
        renglones.append(("", f"SALDO A FAVOR IIBB {JURISDICCIONES[codigo].upper()}", f"=-N{r}", ""))
    cuentas = {901: "1,1,03,06", 902: "1,1,03,08"}
    for codigo, r in filas:
        n = JURISDICCIONES[codigo].upper()
        renglones += [(cuentas.get(codigo, ""), f"PERCEPCION DE IIBB {n}", "", f"=K{r}"), ("", f"RETENCION DE IIBB {n}", "", f"=J{r}"),
                      ("", f"RECAUDAC DE IIBB {n}", "", f"=L{r}"), ("", f"SALDO A FAVOR IIBB {n} (ANTERIOR)", "", f"=O{r}")]
    renglones.append(("", "INGRESOS BRUTOS A PAGAR", "", "=M40"))
    sigue = asiento(44, "ASIENTO - DEVENGAMIENTO DE IIBB", renglones)
    asiento(sigue, "ASIENTO - DEVENGAMIENTO DE IVA", [
        ("2,1,02,01", "IVA DEBITO FISCAL", "=E47", ""), ("1,1,03,13", "IVA A FAVOR 1º PARRAFO", "=E64", ""),
        ("1,1,03,14", "IVA A FAVOR 2º PARRAFO", "=E65", ""), ("1,1,03,15", "IVA CREDITO FISCAL 27%", "", "=E50"),
        ("1,1,03,01", "IVA CREDITO FISCAL 21%", "", "=E48"), ("1,1,03,09", "IVA CREDITO FISCAL 10,5%", "", "=E49"),
        ("", "AJUSTE DE CREDITO FISCAL", "", "=E51"), ("1,1,03,03", "PERCEPCION Y RETENCION DE IVA", "", "=E55"),
        ("", "SALDOS A FAVOR ANTERIORES Y COMPENSACIONES", "", "=E56+E57+E58"), ("", "IVA A PAGAR", "", "=E63")])


def _hoja_controles(wb: Workbook, resultado: dict) -> None:
    h = wb.create_sheet("Controles")
    _cabecera(h, 1, ["Estado", "Control", "Detalle"])
    estados = {"ok": "OK", "aviso": "REVISAR", "error": "ERROR"}
    r = 2
    for c in resultado["controles"]:
        for col, v in enumerate((estados[c["nivel"]], c["titulo"], c["detalle"]), start=1):
            h.cell(r, col, v).alignment = Alignment(wrap_text=True, vertical="top")
        r += 1
    for cruce in resultado["cruces"]:
        for titulo, lista in (("Solo en Xubio", cruce["solo_xubio"]), ("Solo en el organismo", cruce["solo_organismo"])):
            if not lista:
                continue
            r += 1
            h.cell(r, 1, f"{cruce['titulo']} — {titulo}").font = NEGRITA
            r += 1
            _cabecera(h, r, ["Fecha", "Nombre", "Comprobante", "CUIT", "Importe"])
            for m in lista:
                r += 1
                for col, v in enumerate((m["fecha"], m["nombre"], m["numero"], m["cuit"], m["importe"]), start=1):
                    _dato(h, r, col, v)
                h.cell(r, 5).number_format = NUMERO
            r += 1
    for col, ancho in zip("ABCDE", (14, 60, 70, 15, 16)):
        h.column_dimensions[col].width = ancho


def generar(liq: dict, resultado: dict) -> bytes:
    wb = Workbook()
    mes = liq["periodo"][5:] + liq["periodo"][:4]
    # La hoja «Liq» es la activa (queda primera); las de detalle se crean después.
    ventas = _hoja_libro(wb, f"Ventas {mes}", liq["comprobantes"]["ventas"], "Cliente")
    compras = _hoja_libro(wb, f"Compras {mes}", liq["comprobantes"]["compras"], "Proveedor")
    _hoja_movimientos(wb, liq)
    _hoja_liq(wb, liq, ventas, compras)
    _asientos_con_formulas(wb.active, liq)
    _hoja_controles(wb, resultado)
    for i in range(1, 18):
        wb.active.column_dimensions[get_column_letter(i)].width = 17
    wb.active.column_dimensions["A"].width = 34
    wb.active.freeze_panes = "B4"
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()
