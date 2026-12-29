"""El «Borrador del papel de trabajo IVA - IIBB»: Ventas, Compras y Liquidación.

Se arma una sola vez, como celdas con fórmulas, y de ahí salen las dos cosas: el
Excel para descargar y la vista de la página. Para la vista, las fórmulas se
calculan acá mismo: lo que se ve es lo que va a dar el Excel al abrirlo.
"""

from __future__ import annotations

import base64
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from fnmatch import fnmatchcase
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.formatting.rule import FormulaRule
from openpyxl.utils import column_index_from_string, get_column_letter
from xml.sax.saxutils import escape

from .calculo import ADICIONAL_BASE, ADICIONAL_IMPUESTO, JURISDICCIONES, es_monotributista, formula_variables

LOGO = Path(__file__).parent / "recursos" / "logo.jpeg"
CONTABLE = '_-* #,##0.00_-;\\-* #,##0.00_-;_-* "-"??_-;_-@_-'
FORMATOS = {"importe": CONTABLE, "dos": "#,##0.00", "coef": "0.0000", "pct": "0.00%", "cant": "0", "fecha": "dd/mm/yyyy",
            "mes": "mmm-yy", "gral": "General", "grande": '"$" #,##0.00',
            # Los del Excel de la provisión de IIBB.
            "pesos": '_-"$"\\ * #,##0.00_-;\\-"$"\\ * #,##0.00_-;_-"$"\\ * "-"??_-;_-@', "alic": "0.000",
            "pbase": '#,##0.00;[Red]\\-#,##0.00;"-"', "pcoef": '_-* #,##0.0000_-;\\-* #,##0.0000_-;_-* "-"??_-;_-@',
            "palic": '_-* #,##0.000_-;\\-* #,##0.000_-;_-* "-"??_-;_-@', "pcant": '_-* #,##0_-;\\-* #,##0_-;_-* "-"??_-;_-@',
            "pcont": '_-* #,##0.00_-;\\-* #,##0.00_-;_-* "-"??_-;_-@'}

_FINO, _MEDIO = Side(style="thin"), Side(style="medium")
_CELESTE = Side(style="thin", color="8FD3EE")
_CAJA = Border(left=_FINO, right=_FINO, top=_FINO, bottom=_FINO)
_AZUL = PatternFill("solid", start_color="004874")
_CENTRO = Alignment(horizontal="center", vertical="center")
_BLANCA = Font(bold=True, size=10, color="FFFFFF")
# Estilo -> formato de la celda en Excel. La página usa los mismos nombres como clases CSS.
ESTILOS: dict[str, dict] = {
    "titulo": {"font": Font(bold=True, size=24), "alignment": _CENTRO, "border": Border(top=_MEDIO, bottom=_MEDIO)},
    "norma": {"font": Font(size=10), "alignment": _CENTRO, "border": Border(left=_MEDIO, right=_MEDIO)},
    "gris": {"fill": PatternFill("solid", start_color="D9D9D9")},
    "cab": {"font": Font(bold=True, size=12, color="FFFFFF"), "fill": _AZUL, "alignment": _CENTRO, "border": _CAJA},
    "cab2": {"font": _BLANCA, "fill": _AZUL, "alignment": _CENTRO},
    "suma": {"border": Border(top=_FINO)},
    "subtotal": {"fill": PatternFill("solid", start_color="D6DCE4"), "border": Border(top=_FINO, bottom=_FINO)},
    "subtotal2": {"fill": PatternFill("solid", start_color="ACB9CA"), "border": Border(top=_FINO, bottom=_FINO)},
    "centro": {"alignment": _CENTRO},
    "caja": {"border": _CAJA},
    "cajatotal": {"font": Font(bold=True), "border": _CAJA},
    "total": {"font": _BLANCA, "fill": _AZUL, "alignment": _CENTRO, "border": _CAJA},
    # Los de la hoja «Liq» del FO 04-03.
    "lcaja": {"border": Border(left=_MEDIO, right=_MEDIO, top=_MEDIO, bottom=_MEDIO)},
    "ltitulo": {"font": Font(bold=True, size=30), "alignment": _CENTRO, "border": _CAJA},
    "lnorma": {"font": Font(bold=True, size=10), "alignment": _CENTRO, "border": Border(right=_MEDIO)},
    "lnegrita": {"font": Font(bold=True, size=10)},
    "lcab": {"font": Font(bold=True, size=10), "alignment": _CENTRO, "border": Border(bottom=Side(style="double"))},
    "lamarillo": {"fill": PatternFill("solid", start_color="FFFF00")},
    "lverde": {"font": Font(bold=True, size=10), "fill": PatternFill("solid", start_color="99CC00"), "border": Border(bottom=_FINO)},
    "lverdecaja": {"font": Font(bold=True, size=10), "fill": PatternFill("solid", start_color="99CC00"), "alignment": _CENTRO, "border": _CAJA},
    "lclarocaja": {"font": Font(bold=True, size=10), "fill": PatternFill("solid", start_color="CCFFCC"), "alignment": _CENTRO, "border": _CAJA},
    "lizquierda": {"border": Border(left=_FINO)},
    # Provisión de IIBB: título y encabezado oscuros, total gris claro, como el Excel del estudio.
    "ptitulo": {"font": Font(bold=True, size=12, color="FFFFFF"), "fill": PatternFill("solid", start_color="44546A"), "alignment": _CENTRO},
    "pcab": {"font": Font(bold=True, size=12, color="FFFFFF"), "fill": PatternFill("solid", start_color="44546A"),
             "alignment": Alignment(horizontal="center", vertical="center", wrap_text=True)},
    "ptotal": {"fill": PatternFill("solid", start_color="D6DCE4")},
    "ptotalc": {"fill": PatternFill("solid", start_color="D6DCE4"), "alignment": _CENTRO},
    "lderecha": {"border": Border(right=_FINO)},
    # Proyección de IVA, la hoja que recibe el cliente.
    "ytitulo": {"font": Font(bold=True, size=14), "fill": PatternFill("solid", start_color="F1EBEB"), "alignment": Alignment(vertical="center", indent=1),
                "border": Border(*[Side(style="thin", color="C9BFBF")] * 4)},
    "yrotulo": {"font": Font(bold=True, size=11)},
    "ycab": {"font": Font(bold=True, size=11), "fill": PatternFill("solid", start_color="DFF3FC"), "alignment": Alignment(vertical="center"),
             "border": Border(left=_CELESTE, top=_CELESTE, bottom=_CELESTE)},
    "ycabd": {"font": Font(bold=True, size=11), "fill": PatternFill("solid", start_color="DFF3FC"), "alignment": Alignment(horizontal="right", vertical="center"),
              "border": Border(right=_CELESTE, top=_CELESTE, bottom=_CELESTE)},
    "yfila": {"border": Border(bottom=Side(style="thin", color="A6A6A6")), "alignment": Alignment(vertical="center")},
    "ynota": {"font": Font(italic=True, size=9, color="556274")},
    "yfalta": {"font": Font(bold=True, size=9, color="9B2C2C")},
    # El resultado, al pie, en un renglón destacado: rojo si paga, verde si le queda a favor.
    **{f"yres{n}{que}": {"font": Font(bold=True, size=tam, color=tinta), "fill": PatternFill("solid", start_color=fondo),
                         "alignment": Alignment(horizontal=lado, vertical="center", indent=1), "border": Border(**{x: Side(style="thin", color=tinta) for x in (lado, "top", "bottom")})}
       for que, tinta, fondo in (("pagar", "B42318", "FEF3F2"), ("favor", "1F7A4D", "EEF8F2")) for n, tam, lado in (("", 12, "left"), ("importe", 15, "right"))},
    # La tabla de la hoja «Sirtac», como la muestra SIFERE.
    "stcab": {"font": Font(bold=True, size=10), "alignment": _CENTRO, "border": _CAJA},
    "sttotal": {"font": Font(bold=True, size=11), "fill": PatternFill("solid", start_color="EEECE1"), "border": _CAJA},
    "stfila": {"border": Border(left=_FINO, right=_FINO, bottom=_FINO)},
    "stpar": {"fill": PatternFill("solid", start_color="F2F2F2"), "border": Border(left=_FINO, right=_FINO, bottom=_FINO)},
    "control": {"alignment": Alignment(horizontal="right")},  # verde o rojo según lo que dé
    "subtotalblanco": {"font": Font(bold=True, size=10), "border": Border(top=_FINO, bottom=_FINO)},
}


@dataclass
class Celda:
    valor: object = None  # lo que va al Excel: un dato o una fórmula («=…»)
    estilo: str = ""
    formato: str = ""
    columnas: int = 1
    filas: int = 1
    texto: bool = False  # dato leído: aunque empiece con «=», no es una fórmula


class Hoja:
    def __init__(self, nombre: str, anchos: list[float], letra: int = 11):
        self.nombre, self.anchos, self.letra = nombre, list(anchos), letra
        self.marcos: list[str] = []  # rangos con un recuadro fino alrededor
        self.ocultas: set[int] = set()
        self.filas_ocultas: set[int] = set()
        self.celdas: dict[tuple[int, int], Celda] = {}
        # Celda donde empieza -> (PNG, ancho y alto en pantalla). Va encima de una celda unida del mismo tamaño.
        self.imagenes: dict[str, tuple[bytes, int, int]] = {}
        # Corrimiento de cada imagen dentro de su celda, en píxeles (como queda pegada en la planilla).
        self.corrimientos: dict[str, tuple[int, int]] = {}
        self.grilla = True  # las líneas de la cuadrícula de Excel
        self.altos: dict[int, float] = {}  # alto de algunas filas, en puntos

    def poner(self, ref: str, valor=None, estilo: str = "", formato: str = "", hasta: str = "", texto: bool = False) -> None:
        fila, col = _pos(ref)
        f2, c2 = _pos(hasta) if hasta else (fila, col)
        self.celdas[fila, col] = Celda(valor, estilo, formato, c2 - col + 1, f2 - fila + 1, texto)

    def insertar_columna(self, n: int, ancho: float) -> None:
        """Como «Insertar columna» de Excel: corre lo que está a la derecha y las fórmulas que lo miran."""
        def ref(m: re.Match) -> str:
            h1, h2, c1, f1, c2, f2 = m.groups()
            if h1 or h2:  # es de otra hoja: no se corre
                return m[0]
            return ":".join(f"{_correr(c, n)}{f}" for c, f in ((c1, f1), (c2, f2)) if c)

        celdas = {}
        for (f, c), x in self.celdas.items():
            if c < n < c + x.columnas:
                x.columnas += 1
            if not x.texto and isinstance(x.valor, str) and x.valor.startswith("="):
                x.valor = '"'.join(p if i % 2 else _REF.sub(ref, p) for i, p in enumerate(x.valor.split('"')))
            celdas[f, c + (c >= n)] = x
        self.celdas = celdas
        self.marcos = [_REF.sub(ref, m) for m in self.marcos]
        self.anchos.insert(n - 1, ancho)

    @property
    def alto(self) -> int:
        return max(f + c.filas - 1 for (f, _), c in self.celdas.items())


def _correr(letra: str, n: int) -> str:
    c = column_index_from_string(letra)
    return get_column_letter(c + (c >= n))


def _pos(ref: str) -> tuple[int, int]:
    letra, numero = re.fullmatch(r"([A-Z]+)(\d+)", ref).groups()
    return int(numero), column_index_from_string(letra)


# --- Las tres hojas ----------------------------------------------------------------------


def _encabezado(h: Hoja, desde: str, hasta: str, norma: str) -> None:
    h.poner(f"{desde}1", "Papeles de trabajo de Liquidación de IVA e IIBB", "titulo", hasta=f"{hasta}3")
    for i, t in enumerate(("FO 04-03", "Rev 0", "Emisión 07/06/2022"), start=1):
        h.poner(f"{norma}{i}", t, "norma")


_COLUMNAS_LIBRO = [("21", "G"), ("10.5", "I"), ("27", "K"), ("2.5", "M"), ("5", "O")]
_OTRAS = [("retencion_iva", "Q", "Retención IVA"), ("percepcion_iva", "R", "Percepción IVA"), ("percepcion_iibb", "S", "Percepción IIBB"),
          ("internos", "T", "Impuestos internos"), ("no_gravado", "U", "No gravado exento"), ("total", "V", "Total")]


def _sig(letra: str, n: int = 1) -> str:
    return get_column_letter(column_index_from_string(letra) + n)


def _libro(nombre: str, quien: str, filas: list[dict]) -> tuple[Hoja, int]:
    """Los comprobantes con su fila de totales. Devuelve la hoja y el número de esa fila."""
    h = Hoja(nombre, [12, 16, 18, 44, 15, 23] + [17] * 16)
    _encabezado(h, "D", "L", "V")
    titulos = ["Fecha", "Tipo", "Comprobante", quien, "CUIT", "Condición IVA"]
    for a, _ in _COLUMNAS_LIBRO:
        titulos += [f"Neto gravado {a}%", f"IVA {a}%"]
    for i, t in enumerate(titulos + [t for *_, t in _OTRAS]):
        h.poner(f"{get_column_letter(i + 1)}5", t, "cab2")
    usadas = {"K", "L", "V"}
    for r, f in enumerate(filas, start=6):
        h.poner(f"A{r}", date.fromisoformat(f["fecha"]), formato="fecha")
        for col, campo in zip("BCDEF", ("tipo", "numero", "nombre", "cuit", "condicion")):
            h.poner(f"{col}{r}", f[campo], texto=True)
        valores = [(c, f["neto"].get(a, 0)) for a, c in _COLUMNAS_LIBRO] + [(_sig(c), f["iva"].get(a, 0)) for a, c in _COLUMNAS_LIBRO]
        for col, valor in valores + [(c, f[k]) for k, c, _ in _OTRAS]:
            h.poner(f"{col}{r}", valor, formato="dos")
            if valor:
                usadas.add(col)
    ultima = max(5 + len(filas), 6)
    total = ultima + 2
    for i in range(1, 23):
        h.poner(f"{get_column_letter(i)}{total}", None, "suma")
    h.poner(f"C{total}", f"=COUNTA(C6:C{ultima})", "suma", "cant")
    for i in range(7, 23):
        col = get_column_letter(i)
        h.poner(f"{col}{total}", f"=SUM({col}6:{col}{ultima})", "suma", "importe")
    # Como en el modelo: las alícuotas y columnas que casi nunca se usan quedan ocultas si están en cero.
    h.ocultas = {i for i in range(13, 22) if get_column_letter(i) not in usadas}
    return h, total


def _ventas(filas: list[dict]) -> tuple[Hoja, dict[str, str]]:
    h, t = _libro("Ventas", "Cliente", filas)
    ultima = t - 2
    alicuotas = [(a, c) for a, c in _COLUMNAS_LIBRO if a in ("21", "10.5") or any(f["neto"].get(a) or f["iva"].get(a) for f in filas)]
    cols = [_sig("H", i) for i in range(len(alicuotas))]
    tot = _sig(cols[-1])
    r = t + 3
    ri, cf, ng, res, con = r + 1, r + 5, r + 9, r + 11, r + 15
    for (a, _), c in zip(alicuotas, cols):
        h.poner(f"{c}{r}", float(a) / 100, "centro", "pct")
    h.poner(f"{tot}{r}", "Totales", "centro")
    for fila, rotulos in ((ri, ("Ventas RI", "IVA", "Total:")), (cf, ("Ventas CF", "IVA", "Total:")), (ng, ("Ventas NG",)),
                          (res, ("Restituc DF (NC)", "IVA", "Total:")), (con, ("Control", "Neto", "IVA", "NoGr"))):
        for i, rotulo in enumerate(rotulos):
            h.poner(f"G{fila + i}", rotulo)
    for (_, libro), c in zip(alicuotas, cols):
        for i, col in enumerate((libro, _sig(libro))):
            rango, tipo, cond = f"{col}6:{col}{ultima}", f"B6:B{ultima}", f"F6:F{ultima}"
            # La devolución de débito fiscal son las notas de crédito emitidas.
            h.poner(f"{c}{res + i}", f'=SUMIFS({rango},{tipo},"Nota*Cr*dito*")', formato="dos")
            h.poner(f"{c}{cf + i}", f'=SUMIFS({rango},{cond},"Consumidor Final")-SUMIFS({rango},{cond},"Consumidor Final",{tipo},"Nota*Cr*dito*")', formato="dos")
            h.poner(f"{c}{ri + i}", f"={col}{t}-{c}{cf + i}-{c}{res + i}", formato="dos")
            h.poner(f"{c}{con + 1 + i}", f"={c}{ri + i}+{c}{cf + i}+{c}{res + i}", formato="dos")
        for fila in (ri, cf, res):
            h.poner(f"{c}{fila + 2}", f"=SUM({c}{fila}:{c}{fila + 1})", "suma", "dos")
        h.poner(f"{c}{con + 4}", f"=SUM({c}{con + 1}:{c}{con + 3})", "suma", "dos")
    for fila in (ng, con + 3):
        h.poner(f"{tot}{fila}", f"=U{t}" if fila == ng else f"={tot}{ng}", formato="dos")
    for fila in (ri, ri + 1, ri + 2, cf, cf + 1, cf + 2, res, res + 1, res + 2, con + 1, con + 2):
        h.poner(f"{tot}{fila}", f"=SUM({cols[0]}{fila}:{cols[-1]}{fila})", "suma" if fila in (ri + 2, cf + 2, res + 2) else "", "dos")
    h.poner(f"{tot}{con + 4}", f"=SUM({tot}{con + 1}:{tot}{con + 3})", "suma", "dos")
    refs = {"neto": f"Ventas!{tot}{con + 1}", "iva": f"Ventas!{tot}{con + 2}", "total": f"Ventas!V{t}"}
    for (a, _), c in zip(alicuotas, cols):
        refs[f"neto {a}"], refs[f"iva {a}"] = f"Ventas!{c}{con + 1}", f"Ventas!{c}{con + 2}"
    return h, refs


def _compras(filas: list[dict]) -> tuple[Hoja, dict[str, str]]:
    h, t = _libro("Compras", "Proveedor", filas)
    r, refs = t + 3, {}
    for col, texto in zip("GHIJ", ("Compras", "Neto", "IVA", "Total")):
        h.poner(f"{col}{r}", texto, "centro" if col != "G" else "")
    renglones = [x for x in (("10.5", "I"), ("21", "G"), ("27", "K"), ("5", "O"), ("2.5", "M"))
                 if x[0] in ("21", "10.5", "27") or any(f["neto"].get(x[0]) or f["iva"].get(x[0]) for f in filas)]
    for i, (a, col) in enumerate(renglones, start=r + 1):
        h.poner(f"G{i}", f"IVA CF {a.replace('.', ',')}%")
        h.poner(f"H{i}", f"={col}{t}", formato="dos")
        h.poner(f"I{i}", f"={_sig(col)}{t}", formato="dos")
        h.poner(f"J{i}", f"=H{i}+I{i}", formato="dos")
        refs[f"neto {a}"], refs[f"iva {a}"] = f"Compras!H{i}", f"Compras!I{i}"
    fin = r + len(renglones) + 1
    for col in "HIJ":
        h.poner(f"{col}{fin}", f"=SUM({col}{r + 1}:{col}{fin - 1})", "suma", "dos")
    h.poner(f"G{fin + 2}", "De eso, NC recibidas")
    for col, libro in (("H", "GIKMO"), ("I", "HJLNP")):
        h.poner(f"{col}{fin + 2}", "=" + "+".join(f'SUMIFS({c}6:{c}{t - 2},B6:B{t - 2},"Nota*Cr*dito*")' for c in libro), formato="dos")
    h.poner(f"J{fin + 2}", f"=H{fin + 2}+I{fin + 2}", formato="dos")
    return h, refs


def _liquidacion(liq: dict, r: dict, ventas: dict[str, str], compras: dict[str, str]) -> Hoja:
    h = Hoja("Liquidación", [29, 18, 18, 16, 16, 15, 29, 15, 16, 15, 15, 16, 15, 16, 16, 19])
    _encabezado(h, "B", "O", "P")
    periodo, vence = liq["periodo"], liq.get("vencimiento")
    c = liq["cuit"]
    h.poner("A4", f"Cliente: {liq['cliente']}", hasta="B4", texto=True)
    h.poner("C4", f"Período: {periodo[5:]}/{periodo[:4]}", hasta="D4")
    h.poner("A5", f"Cuit: {c[:2]}-{c[2:10]}-{c[10:]}", hasta="B5")
    h.poner("C5", f"Vencimiento: {'/'.join(reversed(vence.split('-'))) if vence else 'sin cargar'}", hasta="D5")
    mono = es_monotributista(liq)
    for fila, texto, formula in ((7, "BASE IMPONIBLE TOTAL", ventas["total"] if mono else ventas["neto"]),
                                 (8, "IVA DF TOTAL", "0" if mono else ventas["iva"]), (9, "TOTAL DE VENTAS", "SUM(B7:B8)")):
        h.poner(f"A{fila}", texto, "gris")
        h.poner(f"B{fila}", f"={formula}", "gris", "importe")

    # --- IIBB
    h.poner("A11", "LIQUIDACIÓN DE IIBB", "cab", hasta="P11")
    for i, texto in enumerate(("JURISDICCIÓN", "COEFICIENTE", "IMPONIBLE", "AJUSTE", "NETO", "IVA", "TOTAL", "ALÍCUOTA", "IMPUESTO", "RETENCIONES",
                               "PERCEPCIONES", "RECAUDAC BCRIA", "A PAGAR", "A FAVOR", "A FAVOR ANT", "PAGO"), start=1):
        h.poner(f"{get_column_letter(i)}12", texto, "cab2")
    f = 13
    for fila in r["iibb"]["filas"]:
        codigo, transporte = fila["codigo"], fila["base_transporte"]
        h.poner(f"A{f}", f"{codigo} - {JURISDICCIONES[codigo]}")
        h.poner(f"B{f}", float(fila["coeficiente"]), formato="coef")
        propias = float(r["base"] - r["iibb"]["general"])  # las ventas de las jurisdicciones nuevas no se reparten
        base = f"($B$7-{propias!r})" if propias else "$B$7"
        h.poner(f"C{f}", float(fila["imponible"]) if fila["nueva"] else f"=ROUND({base}*B{f},2)" + (f"-C{f + 1}" if transporte else ""), formato="importe")
        h.poner(f"D{f}", float(fila["ajuste_base"]), formato="importe")
        h.poner(f"H{f}", float(fila["alicuota"]) / 100, formato="pct")
        extra = ""
        if codigo in ADICIONAL_IMPUESTO:
            extra = f"+ROUND(ROUND(E{f}*H{f},2)*{ADICIONAL_IMPUESTO[codigo]},2)"
        elif codigo in ADICIONAL_BASE:
            extra = f"+ROUND(E{f}*{ADICIONAL_BASE[codigo]},2)"
        suya = next(j for j in liq["jurisdicciones"] if int(j["codigo"]) == codigo)
        extra += formula_variables(suya, f"ROUND(E{f}*H{f},2)" + (f"+I{f + 1}" if transporte else ""), f"E{f}" + (f"+E{f + 1}" if transporte else ""))
        h.poner(f"I{f}", f"=ROUND(E{f}*H{f},2){extra}", formato="importe")
        for col, campo in (("J", "retenciones"), ("K", "percepciones"), ("L", "recaudaciones")):
            h.poner(f"{col}{f}", float(fila[campo]), formato="importe")
        h.poner(f"O{f}", float(fila["saldo_anterior"]), "gris", "importe")
        impuesto = f"I{f}{f'+I{f + 1}' if transporte else ''}"
        h.poner(f"M{f}", f"=MAX({impuesto}-O{f}-J{f}-K{f}-L{f},0)", formato="importe")
        h.poner(f"N{f}", f"=MAX(O{f}+J{f}+K{f}+L{f}-{impuesto},0)", formato="importe")
        filas_fiscales = [f]
        if transporte:
            f += 1
            filas_fiscales.append(f)
            h.poner(f"A{f}", f"{codigo} - Transporte automotor")
            h.poner(f"C{f}", float(transporte), formato="importe")
            h.poner(f"H{f}", float(liq["transporte"]["alicuota"]) / 100, formato="pct")
            h.poner(f"I{f}", f"=ROUND(E{f}*H{f},2)", formato="importe")
        for x in filas_fiscales:
            h.poner(f"E{x}", f"=C{x}+D{x}", formato="importe")
            h.poner(f"F{x}", f"=ROUND(E{x}*0.21,2)", formato="importe")
            h.poner(f"G{x}", f"=E{x}+F{x}", formato="importe")
        f += 1
    t = max(f, 14)  # fila de totales
    for i in range(1, 17):
        h.poner(f"{get_column_letter(i)}{t}", None, "suma")
    for col in "BCDEFGIJKLMNOP":
        h.poner(f"{col}{t}", f"=SUM({col}13:{col}{t - 1})", "suma", "coef" if col == "B" else "importe")

    # --- IVA, a la izquierda
    iva = r["iva"]
    u = t + 3
    h.poner(f"A{u}", "LIQUIDACIÓN DE IVA", "cab", hasta=f"E{u}")
    for col, texto in zip("ABCDE", (None, None, "TOTAL NETO", "IVA", "TOTAL BRUTO")):
        h.poner(f"{col}{u + 1}", texto, "cab2")
    x = u + 2

    def bloque(titulo: str, alicuotas: list[str], refs: dict[str, str], cierre: str, ajuste: float = 0) -> int:
        nonlocal x
        desde = x
        for a in alicuotas:
            h.poner(f"B{x}", float(a) / 100, formato="pct")
            h.poner(f"C{x}", f"={refs[f'neto {a}']}", formato="importe")
            h.poner(f"D{x}", f"={refs[f'iva {a}']}", formato="importe")
            h.poner(f"E{x}", f"=C{x}+D{x}", formato="importe")
            x += 1
        if ajuste:
            h.poner(f"C{x}", "Ajuste", "centro")
            h.poner(f"D{x}", ajuste, formato="importe")
            x += 1
        h.poner(f"A{desde}", titulo, "centro", hasta=f"A{x - 1}")
        for col in "ABE":
            h.poner(f"{col}{x}", None, "subtotal")
        h.poner(f"C{x}", cierre, "subtotal")
        h.poner(f"D{x}", f"=SUM(D{desde}:D{x - 1})", "subtotal", "importe")
        x += 1
        return x - 1

    def presentes(refs, orden):
        return [a for a in orden if f"neto {a}" in refs]

    df = bloque("Débito Fiscal", presentes(ventas, ("10.5", "21", "27", "5", "2.5")), ventas, "Total IVA DF")
    cf = bloque("Crédito Fiscal", presentes(compras, ("21", "10.5", "27", "5", "2.5")), compras, "Total IVA CF", float(iva["ajuste_cf"]))
    sub = x
    for col in "ABE":
        h.poner(f"{col}{sub}", None, "subtotal2")
    h.poner(f"C{sub}", "SUBTOTAL", "subtotal2")
    h.poner(f"D{sub}", f"=D{df}-D{cf}", "subtotal2", "importe")
    ret = sub + 1
    h.poner(f"A{ret}", "Ret./ Percep.", "centro")
    h.poner(f"D{ret}", float(iva["percepciones"] + iva["retenciones"]), formato="importe")
    ant = ret + 1
    h.poner(f"A{ant}", "Saldo a Favor Per. Ant.", "centro", hasta=f"A{ant + 1}")
    h.poner(f"C{ant}", "I párrafo")
    h.poner(f"D{ant}", float(iva["tecnico_anterior"]), "gris", "importe")
    h.poner(f"C{ant + 1}", "II párrafo")
    h.poner(f"D{ant + 1}", float(iva["libre_anterior"]), "gris", "importe")
    fin, comp = ant + 2, ""
    if iva["compensaciones"]:
        h.poner(f"A{fin}", "Compensaciones", "centro")
        h.poner(f"D{fin}", float(iva["compensaciones"]), "gris", "importe")
        comp, fin = f"+D{fin}", fin + 1
    fin += 1
    h.poner(f"A{fin}", "Saldo final", "centro", hasta=f"A{fin + 1}")
    h.poner(f"C{fin}", "I párrafo")
    h.poner(f"D{fin}", f"=D{ant}-D{sub}", formato="importe")
    h.poner(f"C{fin + 1}", "II párrafo")
    h.poner(f"D{fin + 1}", f"=D{ant + 1}+D{ret}{comp}", formato="importe")
    cierre = fin + 3
    h.poner(f"A{cierre}", "TOTAL", "total", hasta=f"C{cierre}")
    h.poner(f"D{cierre}", f"=D{fin}+D{fin + 1}", "total", "importe")
    h.poner(f"E{cierre}", f'=IF(D{cierre}>0,"Saldo a favor",IF(D{cierre}<0,"Saldo a pagar","Sin saldo"))', "total")

    # --- Asientos, a la derecha
    def asiento(desde: int, titulo: str, renglones: list[tuple[str, str, str]]) -> int:
        h.poner(f"G{desde}", titulo, "cab", hasta=f"I{desde}")
        for col, texto in zip("GHI", ("Descripción", "Debe", "Haber")):
            h.poner(f"{col}{desde + 1}", texto, "cab2")
        for i, (texto, debe, haber) in enumerate(renglones, start=desde + 2):
            h.poner(f"G{i}", texto, "caja")
            h.poner(f"H{i}", debe or None, "caja", "dos")
            h.poner(f"I{i}", haber or None, "caja", "dos")
        ultimo = desde + 1 + len(renglones)
        h.poner(f"G{ultimo + 1}", "TOTALES", "cajatotal")
        for col in "HI":
            h.poner(f"{col}{ultimo + 1}", f"=SUM({col}{desde + 2}:{col}{ultimo})", "cajatotal", "dos")
        return ultimo + 3

    sigue = asiento(u, "ASIENTO - DEVENGAMIENTO DE IIBB", [
        ("INGRESOS BRUTOS", f"=I{t}", ""), ("IIBB A FAVOR", f"=N{t}", ""), ("PERCEPCION DE IIBB", "", f"=K{t}"),
        ("RETENCIONES", "", f"=J{t}"), ("RETENCIONES BANCARIAS", "", f"=L{t}"), ("IIBB A FAVOR (ANT)", "", f"=O{t}"),
        ("INGRESOS BRUTOS A PAGAR", "", f"=M{t}")])
    resto = f"D{fin + 1}+MIN(D{fin},0)"
    asiento(sigue, "ASIENTO - DEVENGAMIENTO DE IVA", [
        ("IVA DEBITO FISCAL", f"=D{df}", ""), ("IVA A FAVOR (NUEVO)", f"=MAX(D{fin},0)+MAX({resto},0)", ""),
        ("IVA CREDITO FISCAL TOTAL", "", f"=D{cf}"), ("PERCEP/RETEN IVA", "", f"=D{ret}"),
        ("IVA A FAVOR (ANT)", "", f"=D{ant}+D{ant + 1}{comp}"), ("IVA A PAGAR", "", f"=MAX(-({resto}),0)")])
    return h


def hojas(liq: dict, resultado: dict) -> list[Hoja]:
    ventas, refs_v = _ventas(liq["comprobantes"]["ventas"])
    compras, refs_c = _compras(liq["comprobantes"]["compras"])
    return [_liquidacion(liq, resultado, refs_v, refs_c), ventas, compras]


# --- Cálculo de las fórmulas, para la vista --------------------------------------------------


_REF = re.compile(r"(?:(?:'([^']+)'|(\w+))!)?\$?([A-Z]{1,2})\$?(\d+)(?::\$?([A-Z]{1,2})\$?(\d+))?")


def _redondear(valor, decimales=0):
    paso = Decimal(1).scaleb(-int(decimales))
    return float(Decimal(repr(round(valor, 9))).quantize(paso, rounding=ROUND_HALF_UP))


def _cumple(valor, criterio) -> bool:
    if isinstance(criterio, (int, float)):
        return isinstance(valor, (int, float)) and abs(valor - criterio) < 1e-9
    return fnmatchcase(str(valor or "").lower(), str(criterio).lower())


def _countifs(*criterios):
    return sum(all(_cumple(v, c) for v, c in zip(fila, criterios[1::2])) for fila in zip(*criterios[::2]))


def _sumifs(rango, *criterios):
    pares = list(zip(criterios[::2], criterios[1::2]))
    return sum(v for i, v in enumerate(rango) if isinstance(v, (int, float)) and all(_cumple(r[i], c) for r, c in pares))


def _color(valor) -> str:
    """El control de un renglón: en rojo si falta del otro lado."""
    return "controlno" if isinstance(valor, str) and valor.startswith("No ") else "controlsi"


_FUNCIONES = {
    "SUM": lambda r: sum(v for v in r if isinstance(v, (int, float))), "COUNTA": lambda r: sum(v not in (None, "") for v in r),
    "ROUND": _redondear, "MAX": max, "MIN": min, "IF": lambda c, a, b: a if c else b, "SUMIFS": _sumifs, "COUNTIFS": _countifs, "ABS": abs,
}


class Calculadora:
    """Resuelve las fórmulas de este archivo (solo las que escribe este módulo)."""

    def __init__(self, libro: list[Hoja]):
        self.libro = {h.nombre: h for h in libro}
        self.listos: dict[tuple, object] = {}

    def valor(self, hoja: str, fila: int, col: int):
        clave = (hoja, fila, col)
        if clave not in self.listos:
            c = self.libro[hoja].celdas.get((fila, col))
            es_formula = c and not c.texto and isinstance(c.valor, str) and c.valor.startswith("=")
            self.listos[clave] = self._resolver(hoja, c.valor[1:]) if es_formula else (c.valor if c else None)
        return self.listos[clave]

    def _resolver(self, hoja: str, formula: str):
        def cambiar(m: re.Match) -> str:
            h1, h2, c1, f1, c2, f2 = m.groups()
            return f"V({(h1 or h2 or hoja)!r},{column_index_from_string(c1)},{f1},{column_index_from_string(c2) if c2 else 0},{f2 or 0})"

        def leer(h, c1, f1, c2, f2):
            if c2:
                return [self.valor(h, f, c) for f in range(f1, f2 + 1) for c in range(c1, c2 + 1)]
            return self.valor(h, f1, c1) or 0

        partes = formula.split('"')  # lo que está entre comillas es texto: no lleva referencias
        codigo = "".join(_REF.sub(cambiar, p) if i % 2 == 0 else repr(p) for i, p in enumerate(partes))
        resultado = eval(codigo, {"__builtins__": {}}, {**_FUNCIONES, "V": leer})  # noqa: S307 (fórmulas propias, sin datos de afuera)
        return round(resultado, 6) if isinstance(resultado, float) else resultado


# --- Salidas ---------------------------------------------------------------------------------


def vista(liq: dict, resultado: dict) -> list[dict]:
    """Las hojas como las muestra la página: cada fila con sus celdas, ya calculadas."""
    return pintar(hojas(liq, resultado))


def pintar(libro: list[Hoja], cuantas: int | None = None) -> list[dict]:
    """Las primeras `cuantas` hojas, con las fórmulas resueltas; las demás solo se usan para calcular."""
    calculadora = Calculadora(libro)
    salida = []
    for h in libro[:cuantas]:
        _ensanchar(h, calculadora)
        bordes = _bordes(h)
        visibles = [c for c in range(1, len(h.anchos) + 1) if c not in h.ocultas]
        tapadas = {(f + i, c + j) for (f, c), x in h.celdas.items() for i in range(x.filas) for j in range(x.columnas) if i or j}
        filas = []
        for f in range(1, h.alto + 1):
            if f in h.filas_ocultas:
                continue
            fila = []
            for c in visibles:
                if (f, c) in tapadas:
                    continue
                x = h.celdas.get((f, c))
                if not x:
                    fila.append({"b": bordes[f, c]} if (f, c) in bordes else {})
                    continue
                v = calculadora.valor(h.nombre, f, c)
                dato = {"ref": f"{get_column_letter(c)}{f}", "v": v.isoformat() if isinstance(v, date) else v, "e": _color(v) if x.estilo == "control" else x.estilo, "f": x.formato,
                        "c": sum(c <= n < c + x.columnas for n in visibles), "r": x.filas, "b": bordes.get((f, c), "")}
                if not x.texto and isinstance(x.valor, str) and x.valor.startswith("="):
                    dato["formula"] = x.valor
                if dato["ref"] in h.imagenes:
                    png, ancho, _ = h.imagenes[dato["ref"]]
                    dato["img"], dato["iw"] = "data:image/png;base64," + base64.b64encode(png).decode(), ancho
                fila.append({k: d for k, d in dato.items() if d not in (None, "", 1) or k == "v"})
            filas.append(fila)
        salida.append({"nombre": h.nombre, "anchos": [h.anchos[c - 1] for c in visibles], "filas": filas})
    return salida


def excel(liq: dict, resultado: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for h in hojas(liq, resultado):
        hoja = escribir(wb, h)
        if h.nombre != "Liquidación":
            hoja.freeze_panes = "A6"
            hoja.print_title_rows = "5:5"
        hoja.page_setup.fitToHeight = 1 if h.nombre == "Liquidación" else 0
    # El orden del modelo: Ventas, Compras, Liquidación. Se abre en la Liquidación.
    wb.move_sheet("Liquidación", 2)
    wb.active = 2
    for hoja in wb.worksheets:
        hoja.sheet_view.tabSelected = hoja.title == "Liquidación"
    return guardar(wb)


# --- Que los importes entren en su columna ------------------------------------------------


def ancho_de(valor, contable: bool = False, letra: float = 11, negrita: bool = False) -> float:
    """El ancho de columna que necesita un importe. Si no entra, Excel muestra «########»."""
    texto = f"{abs(valor):,.2f}"
    return round((len(texto) + (valor < 0) + (2 if contable else 0)) * letra / 11 * (1.08 if negrita else 1) + 1.2, 2)


def _ensanchar(h: Hoja, calculadora: "Calculadora") -> None:
    for (f, c), x in h.celdas.items():
        v = calculadora.valor(h.nombre, f, c) if x.formato in ("importe", "dos") and x.columnas == 1 and c <= len(h.anchos) else None
        if isinstance(v, (int, float)):
            letra = ESTILOS.get(x.estilo, {}).get("font")
            h.anchos[c - 1] = max(h.anchos[c - 1], ancho_de(v, x.formato == "importe", (letra and letra.sz) or h.letra, bool(letra and letra.b)))


def _bordes(h: Hoja) -> dict[tuple[int, int], str]:
    """Qué lados lleva cada celda que está al borde de un marco: «l», «r», «t», «b»."""
    salida: dict[tuple[int, int], str] = {}
    for marco in h.marcos:
        (f1, c1), (f2, c2) = map(_pos, marco.split(":"))
        for f in range(f1, f2 + 1):
            for c in range(c1, c2 + 1):
                lados = "l" * (c == c1) + "r" * (c == c2) + "t" * (f == f1) + "b" * (f == f2)
                if lados:
                    salida[f, c] = salida.get((f, c), "") + lados
    return salida


_LADOS = {"l": "left", "r": "right", "t": "top", "b": "bottom"}


def guardar(wb: Workbook) -> bytes:
    """Cierra el Excel: ensancha las columnas donde no entra un importe y deja escritos los resultados.

    openpyxl guarda las fórmulas sin su resultado: hasta que Excel recalcula (en la vista protegida,
    el correo o el teléfono no lo hace) se verían vacías.
    """
    libro = []
    for hoja in wb.worksheets:
        h = Hoja(hoja.title, [])
        for celda in (x for fila in hoja.iter_rows() for x in fila if x.value is not None):
            h.celdas[celda.row, celda.column] = Celda(celda.value, texto=celda.data_type == "s")
        libro.append(h)
    calculadora = Calculadora(libro)
    for hoja in wb.worksheets:
        unidas = {(r.min_row, r.min_col) for r in hoja.merged_cells.ranges}
        for celda in (x for fila in hoja.iter_rows() for x in fila if "#,##0.00" in x.number_format and (x.row, x.column) not in unidas):
            v = calculadora.valor(hoja.title, celda.row, celda.column)
            if isinstance(v, (int, float)):
                columna = hoja.column_dimensions[get_column_letter(celda.column)]
                columna.width = max(columna.width, ancho_de(v, "_-" in celda.number_format, celda.font.sz or 11, bool(celda.font.b)))
    crudo, salida = io.BytesIO(), io.BytesIO()
    wb.save(crudo)

    def con_resultado(m: re.Match, nombre: str) -> str:
        v = calculadora.valor(nombre, *_pos(m[1]))
        tipo, texto = (' t="str"', escape(v)) if isinstance(v, str) else ("", repr(v or 0))
        return f'<c r="{m[1]}"{m[2]}{tipo}>{m[3]}<v>{texto}</v></c>'
    with zipfile.ZipFile(crudo) as z, zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as nuevo:
        for info in z.infolist():
            datos = z.read(info)
            hoja = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", info.filename)
            if hoja:
                nombre = wb.worksheets[int(hoja[1]) - 1].title
                datos = re.sub(r'<c r="([A-Z]+\d+)"((?: s="\d+")?)>(<f>[^<]*</f>)<v ?(?:/>|></v>)</c>',
                               lambda m: con_resultado(m, nombre), datos.decode("utf-8")).encode("utf-8")
            nuevo.writestr(info.filename, datos)
    return salida.getvalue()


def _tramos(filas: list[int]) -> list[tuple[int, int]]:
    """[7, 8, 9, 51, 52] -> [(7, 9), (51, 52)]"""
    tramos: list[tuple[int, int]] = []
    for f in sorted(filas):
        if tramos and tramos[-1][1] == f - 1:
            tramos[-1] = (tramos[-1][0], f)
        else:
            tramos.append((f, f))
    return tramos


def escribir(wb: Workbook, h: Hoja, logo: bool = True):
    """Pasa una hoja a un Excel, con fórmulas, formatos y logo."""
    hoja = wb.create_sheet(h.nombre)
    hoja.sheet_view.showGridLines = h.grilla
    for f, alto in h.altos.items():
        hoja.row_dimensions[f].height = alto
    for (f, c), x in h.celdas.items():
        celda = hoja.cell(f, c, x.valor)
        if x.texto:
            celda.data_type = "s"
        if x.formato:
            celda.number_format = FORMATOS[x.formato]
        if x.columnas > 1 or x.filas > 1:
            hoja.merge_cells(start_row=f, start_column=c, end_row=f + x.filas - 1, end_column=c + x.columnas - 1)
        estilo = ESTILOS.get(x.estilo, {})
        if "font" not in estilo and h.letra != 11:
            estilo = {**estilo, "font": Font(size=h.letra)}
        for i in range(x.filas):
            for j in range(x.columnas):
                for atributo, valor in estilo.items():
                    if atributo == "border":
                        # En las celdas unidas el borde va solo por afuera: adentro se verían rayas negras.
                        valor = Border(left=valor.left if j == 0 else None, right=valor.right if j == x.columnas - 1 else None,
                                       top=valor.top if i == 0 else None, bottom=valor.bottom if i == x.filas - 1 else None)
                    setattr(hoja.cell(f + i, c + j), atributo, valor)
    # En el Excel el color del control también es vivo: si se corrige un renglón, cambia.
    columnas: dict[int, list[int]] = {}
    for (f, c), x in h.celdas.items():
        if x.estilo == "control":
            columnas.setdefault(c, []).append(f)
    for c, filas in columnas.items():
        letra = get_column_letter(c)
        for condicion, fondo, tinta in ((f'LEFT({letra}{filas[0]},3)="No "', "FFC7CE", "9C0006"), (f'LEN({letra}{filas[0]})>0', "C6EFCE", "006100")):
            hoja.conditional_formatting.add(" ".join(f"{letra}{a}:{letra}{b}" for a, b in _tramos(filas)), FormulaRule(
                formula=[condicion], fill=PatternFill("solid", bgColor=fondo), font=Font(color=tinta), stopIfTrue=True))
    for (f, c), lados in _bordes(h).items():
        celda = hoja.cell(f, c)
        propios = {n: getattr(celda.border, n) for n in _LADOS.values()}
        celda.border = Border(**propios | {_LADOS[x]: _FINO for x in lados if not (propios[_LADOS[x]] and propios[_LADOS[x]].style)})
    for i, ancho in enumerate(h.anchos, start=1):
        hoja.column_dimensions[get_column_letter(i)].width = ancho
        hoja.column_dimensions[get_column_letter(i)].hidden = i in h.ocultas
    for ref, (png, ancho, alto) in h.imagenes.items():
        imagen = Image(io.BytesIO(png))
        imagen.width, imagen.height = ancho, alto
        dx, dy = h.corrimientos.get(ref, (0, 0))
        if dx or dy:
            from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
            from openpyxl.drawing.xdr import XDRPositiveSize2D
            from openpyxl.utils.units import pixels_to_EMU
            fila, col = _pos(ref)
            imagen.anchor = OneCellAnchor(_from=AnchorMarker(col=col - 1, row=fila - 1, colOff=pixels_to_EMU(dx), rowOff=pixels_to_EMU(dy)),
                                          ext=XDRPositiveSize2D(pixels_to_EMU(ancho), pixels_to_EMU(alto)))
            hoja.add_image(imagen)
        else:
            hoja.add_image(imagen, ref)
    if logo and LOGO.exists():
        logo = Image(str(LOGO))
        logo.height, logo.width = 56, round(56 * logo.width / logo.height)
        hoja.add_image(logo, "A1")
    for f in h.filas_ocultas:
        hoja.row_dimensions[f].hidden = True
    hoja.page_setup.orientation, hoja.page_setup.paperSize = "landscape", 9
    hoja.page_setup.fitToWidth = hoja.page_setup.fitToHeight = 1
    hoja.sheet_properties.pageSetUpPr.fitToPage = True
    return hoja
