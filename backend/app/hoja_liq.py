"""La hoja «Liq» del FO 04-03: las mismas celdas, rótulos, colores y filas ocultas que la planilla del estudio.

Las cuentas son las de la planilla. Se aparta en los dos asientos, que en la original no
balancean, y en que no lleva el bloque «Pago fuera de término» del costado.
"""

from __future__ import annotations

from datetime import date

from .borrador import Hoja
from .hojas_fo import tiene_sirtac
from .calculo import ADICIONAL_BASE, ADICIONAL_IMPUESTO, JURISDICCIONES, es_monotributista, formula_variables, nuevas

FILA_JURISDICCION = {901: 14, 902: 16, **{c: 17 + i for i, c in enumerate(range(903, 925))}}
_ROTULOS = {901: "901-CABA", 902: "902-BUENOS AIRES (*)", 922: "922-SGO. DEL ESTERO", 923: "923-T.DEL FUEGO A.I.A.S."}
_ANCHOS = [19.25, 22.38, 14.75, 14.38, 14.75, 13, 14.75, 9, 28.88, 11.63, 13.75, 14.75, 14.13, 15.25, 14.75, 17.25]
COLUMNA_VARIABLE = 10
_CORTOS = {901: "CABA", 902: "PROV BS AS"}


def _rotulo(codigo: int) -> str:
    sin_acentos = str.maketrans("ÁÉÍÓÚ", "AEIOU")
    return _ROTULOS.get(codigo, f"{codigo}-{JURISDICCIONES[codigo].upper().translate(sin_acentos)}")


def _con_variable(h: Hoja, formulas: dict[int, str]) -> None:
    """Agrega VARIABLE al lado de IMPUESTO, que pasa a ser el total: alícuota por neto más la variable."""
    h.insertar_columna(COLUMNA_VARIABLE, 14.75)
    h.poner("J13", "VARIABLE", "lcab")
    for f in FILA_JURISDICCION.values():
        h.poner(f"J{f}", f"={formulas[f].removeprefix('+')}" if f in formulas else 0, formato="importe")
        if f in formulas:
            h.celdas[f, 9].valor += f"+J{f}"
    h.poner("J40", "=SUM(J14:J38)", "suma", "importe")
    for (f, c), x in list(h.celdas.items()):
        if c == 9 and x.estilo == "subtotalblanco":  # que no quede cortada la raya del total de los asientos
            h.poner(f"J{f}", None, x.estilo)


def armar(liq: dict, ventas: dict[str, str], compras: dict[str, str], sumar) -> Hoja:
    """`ventas` y `compras` dicen en qué celda está cada total; `sumar(impuesto, tipo)`, la fórmula de los créditos."""
    h = Hoja(f"Liq {liq['periodo'][5:]}{liq['periodo'][:4]}", _ANCHOS, letra=10)
    codigos = [int(j["codigo"]) for j in liq["jurisdicciones"]]
    por_codigo = {int(j["codigo"]): j for j in liq["jurisdicciones"]}
    mono = es_monotributista(liq)
    # Las nuevas no tienen coeficiente: su base son sus ventas, que salen de la base que se reparte.
    propias = nuevas(liq)
    menos = "".join(f"-C{FILA_JURISDICCION[c]}" for c in propias)

    h.poner("A1", None, "lcaja", hasta="B3")
    h.poner("C1", "Papeles de trabajo de Liquidación de IVA e IIBB", "ltitulo", hasta="O3")
    for i, texto in enumerate(("FO 04-03", "Rev 0", "Emisión 07/06/2022"), start=1):
        h.poner(f"P{i}", texto, "lnorma")

    # --- Encabezado
    anio, mes = map(int, liq["periodo"].split("-"))
    c = liq["cuit"]
    h.poner("A4", "Cliente:", "lnegrita")
    h.poner("B4", liq["cliente"], "lnegrita", hasta="C4", texto=True)
    h.poner("A5", "Cuit:", "lnegrita")
    h.poner("B5", f"{c[:2]}-{c[2:10]}-{c[10:]}", "lnegrita")
    h.poner("A6", "Período:", "lnegrita")
    h.poner("B6", date(anio, mes, 1), "centro", "mes")
    h.poner("A7", "Vencimiento:", "lnegrita")
    h.poner("B7", date.fromisoformat(liq["vencimiento"]) if liq.get("vencimiento") else None, "centro", "fecha")
    alicuotas = ("21", "10.5", "27", "5", "2.5")
    for fila, texto, formula in (
        (8, "BASE IMPONIBLE TOTAL", (ventas["total"] if mono else "+".join(ventas[f"neto {a}"] for a in alicuotas)) + menos),
        (9, "IVA DF TOTAL", "+".join(ventas[f"iva {a}"] for a in alicuotas)),
        (10, "TOTAL DE VENTAS", ("B8" if mono else "B8+B9") + menos.replace("-", "+")),
    ):
        h.poner(f"A{fila}", texto, "lnegrita")
        h.poner(f"B{fila}", f"={formula}", "lnegrita", "importe")
    if mono:
        h.poner("C8", "Monotributista: la base es el total facturado")
    if propias:
        h.poner("C9" if mono else "C8", f"Sin las ventas de {', '.join(JURISDICCIONES[c] for c in propias)}: jurisdicción nueva, tributa por sus ventas", hasta="H9" if mono else "H8")

    # --- IIBB
    h.poner("A12", "LIQUIDACIÓN IIBB", "lnegrita")
    for i, texto in enumerate(("Jurisdicción", "COEFICIENTE", "IMPONIBLE", "SIN COEFICIENTE", "NETO", "IVA", "TOTAL", "ALICUOTA", "IMPUESTO", "RETENCIONES",
                               "PERCEPCIONES", "SIRCREB y SIRTAC" if tiene_sirtac(liq) else "RECAUDAC BCRIA", "A PAGAR", "A FAVOR", "A FAVOR ANT", "Pago")):
        h.poner(f"{chr(65 + i)}13", texto, "lcab")
    transporte = liq["transporte"]
    variables: dict[int, str] = {}
    for codigo, f in FILA_JURISDICCION.items():
        j = por_codigo.get(codigo, {})
        if codigo > 902 and codigo not in por_codigo:
            h.filas_ocultas.add(f)
        h.poner(f"A{f}", _rotulo(codigo), "lamarillo")
        h.poner(f"B{f}", 0 if codigo in propias else j.get("coeficiente", 0), formato="coef")
        h.poner(f"C{f}", f"=ROUND({ventas[f'provincia {codigo}']},2)" if codigo in propias else f"=ROUND(B8*B{f},2)" + ("-C15" if codigo == 901 else ""), formato="dos")
        h.poner(f"D{f}", j.get("ajuste_base") or None, formato="dos")
        h.poner(f"H{f}", round(j.get("alicuota", 0) / 100, 8), formato="gral")
        # San Juan y Tierra del Fuego llevan un adicional sobre el impuesto o sobre la base.
        extra = f"+ROUND(ROUND(H{f}*E{f},2)*{ADICIONAL_IMPUESTO[codigo]},2)" if codigo in ADICIONAL_IMPUESTO else \
            f"+ROUND(E{f}*{ADICIONAL_BASE[codigo]},2)" if codigo in ADICIONAL_BASE else ""
        # CABA: el impuesto y la base incluyen la fila de transporte.
        # Lo que cargó la persona va en su propia columna.
        variable = formula_variables(j, f"ROUND(H{f}*E{f},2)" + ("+I15" if codigo == 901 else ""), f"E{f}" + ("+E15" if codigo == 901 else ""))
        if variable:
            variables[f] = variable
        h.poner(f"I{f}", f"=ROUND(H{f}*E{f},2){extra}", formato="importe")
        for col, tipo in (("J", "retencion"), ("K", "percepcion"), ("L", "recaudacion")):
            # Lo informado para una jurisdicción que no está en la liquidación no se toma: lo avisan los controles.
            h.poner(f"{col}{f}", f"={sumar(codigo, tipo)}" if codigo in por_codigo else 0, formato="importe")
        # El saldo de CABA incluye el impuesto de la fila de transporte: es una sola declaración jurada.
        impuesto = f"I{f}{'+I15' if codigo == 901 else ''}"
        # A favor = a favor anterior + retenciones + percepciones + recaudaciones - impuesto. Si da negativo, va a pagar.
        h.poner(f"M{f}", f"=MAX({impuesto}-O{f}-J{f}-K{f}-L{f},0)", formato="importe")
        h.poner(f"N{f}", f"=MAX(O{f}+J{f}+K{f}+L{f}-{impuesto},0)", formato="importe")
        h.poner(f"O{f}", j.get("saldo_anterior", 0), "lamarillo", "dos")
    h.poner("A15", "901-CABA", "lamarillo")
    h.poner("B15", "Tpte Automotor Cargas NCP")
    h.poner("C15", "=C41", formato="dos")
    h.poner("H15", round(transporte["alicuota"] / 100, 8), formato="gral")
    h.poner("I15", "=ROUND(H15*E15,2)", formato="importe")
    for f in range(14, 39):
        h.poner(f"E{f}", f"=C{f}+D{f}", formato="dos")
        h.poner(f"F{f}", f"=ROUND(E{f}*0.21,2)", formato="dos")
        h.poner(f"G{f}", f"=E{f}+F{f}", formato="dos")
    h.filas_ocultas.add(39)
    h.poner("A40", transporte["base"], formato="dos")
    for col in "BCDEFGIJKLMNO":
        h.poner(f"{col}40", f"=SUM({col}14:{col}38)", "suma", "coef" if col == "B" else "importe")
    h.poner("P40", "=O40+N40", formato="dos")
    h.poner("A41", "=B8-A40", formato="dos")
    h.poner("C41", "=ROUND(A40*B14,2)", formato="dos")

    # --- IVA
    iva = liq["iva"]
    for col, texto in zip("ABCDEF", ("LIQUIDACIÓN IVA", None, None, "Total Neto", "IVA", "Total Bruto")):
        h.poner(f"{col}44", texto, "lverde")
    h.poner("B45", "Débito Fiscal RI")
    h.poner("B48", "Crédito Fiscal")
    # 2,5 % y 5 % no tienen fila en la planilla: se suman con la de 10,5 % para que no se pierdan.
    grupos = {"10.5": ("10.5", "5", "2.5"), "21": ("21",), "27": ("27",)}
    for f, libro, a in ((45, ventas, "10.5"), (46, ventas, "21"), (48, compras, "21"), (49, compras, "10.5"), (50, compras, "27")):
        tomar = grupos[a] + (("27",) if f == 46 else ())
        h.poner(f"C{f}", float(a) / 100, formato="pct")
        h.poner(f"D{f}", "=" + "+".join(libro[f"neto {x}"] for x in tomar), formato="dos")
        h.poner(f"E{f}", "=" + "+".join(libro[f"iva {x}"] for x in tomar), formato="dos")
        if f < 48:
            h.poner(f"F{f}", f"=D{f}+E{f}", formato="dos")
    for celda, valor, estilo in (
        ("E47", "=SUM(E45:E46)", "suma"), ("D51", "Ajuste", ""), ("E51", iva["ajuste_cf"], ""),
        ("C52", "Total IVA CF", ""), ("D52", "=SUM(D48:D50)", "suma"), ("E52", "=SUM(E48:E51)", "suma"),
        ("C53", "Subtotal", ""), ("E53", "=E47-E52", "lamarillo"),
        ("B55", "Ret./ Percep.", ""), ("E55", f"={sumar('IVA', 'percepcion')}+{sumar('IVA', 'retencion')}", ""),
        ("B56", "Saldo a Favor Per. Ant.", ""), ("D56", "I párrafo", ""), ("E56", iva["saldo_tecnico"], ""),
        ("D57", "II párrafo", ""), ("E57", iva["saldo_libre"], ""), ("D58", "compensaciones", ""), ("E58", iva["compensaciones"], ""),
        ("B60", "Saldo final", ""), ("D60", "I párrafo", ""), ("E60", "=E56-E53", "lamarillo"),
        ("D61", "II párrafo", ""), ("E61", "=E57+E58+E55", "lamarillo"),
        ("B63", "Total", "lnegrita"), ("E63", "=E60+E61", "lamarillo"),
        ("F63", '=IF(E63>0,"Saldo a favor",IF(E63<0,"Saldo a pagar","Sin saldo"))', "lamarillo"),
    ):
        numero = not isinstance(valor, str) or valor.startswith("=") and celda != "F63"
        h.poner(celda, valor, estilo, "dos" if numero else "")

    h.marcos.append("A44:F69")

    # --- Asientos, al costado
    def asiento(desde: int, titulo: str, estilo: str, renglones: list[tuple[str, str, str, str]]) -> int:
        h.poner(f"H{desde}", titulo, estilo, hasta=f"M{desde}")
        for f, (cuenta, detalle, debe, haber) in enumerate(renglones, start=desde + 1):
            h.poner(f"H{f}", cuenta or None, "lizquierda")
            h.poner(f"I{f}", detalle)
            h.poner(f"L{f}", debe or None, formato="dos")
            h.poner(f"M{f}", haber or None, "lderecha", "dos")
        fin = desde + len(renglones) + 1
        for col in "HIJKLM":
            h.poner(f"{col}{fin}", "TOTAL" if col == "J" else f"=SUM({col}{desde + 1}:{col}{fin - 1})" if col in "LM" else None, "subtotalblanco", "dos" if col in "LM" else "")
        h.marcos.append(f"H{desde}:M{fin}")
        return fin

    # Las dos de siempre van aunque no estén en el mes, para que cada renglón quede en su celda.
    todos = sorted({901, 902} | set(codigos))
    n = {x: _CORTOS.get(x, JURISDICCIONES[x].upper()) for x in todos}
    fila = FILA_JURISDICCION
    fin = asiento(44, "ASIENTO - DEVENGAMIENTO DE IIBB", "lverdecaja", [
        ("4,1,01,00", "INGRESOS BRUTOS", "=I40", ""),
        *[("1,1,03,06" if x == 902 else "", f"SALDO A FAVOR IIBB {n[x]}", f"=N{fila[x]}", "") for x in todos],
        *[({901: "1,1,03,06", 902: "1,1,03,08"}.get(x, ""), f"PERCEPCION DE IIBB {n[x]}", "", f"=K{fila[x]}") for x in todos],
        *[("", f"RETENCION DE IIBB {n[x]}", "", f"=J{fila[x]}") for x in todos],
        *[("", f"RECAUDAC DE IIBB {n[x]}", "", f"=L{fila[x]}") for x in todos],
        *[("", f"SALDO A FAVOR IIBB {n[x]}", "", f"=O{fila[x]}") for x in todos],
        ("", "INGRESOS BRUTOS A PAGAR", "", "=M40")])
    asiento(max(60, fin + 3), "ASIENTO - DEVENGAMIENTO DE IVA", "lclarocaja", [
        ("2,1,02,01", "IVA DEBITO FISCAL", "=E47", ""),
        ("1,1,03,13", "IVA A FAVOR 1º PARRAFO", "=MAX(E60,0)", "=E56"),
        ("1,1,03,14", "IVA A FAVOR 2º PARRAFO", "=MAX(E61+MIN(E60,0),0)", "=E57+E58"),
        ("1,1,03,15", "IVA CREDITO FISCAL 27%", "", "=E50"),
        ("1,1,03,01", "IVA CREDITO FISCAL 21%", "", "=E48+E51"),
        ("1,1,03,09", "IVA CREDITO FISCAL 10,5%", "", "=E49"),
        ("1,1,03,03", "PERCEPCION DE IVA", "", "=E55"),
        ("", "IVA A PAGAR", "", "=MAX(-(E61+MIN(E60,0)),0)")])
    if variables:
        _con_variable(h, variables)
    return h
