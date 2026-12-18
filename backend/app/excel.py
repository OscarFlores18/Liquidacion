"""Arma el FO 04-03 en Excel, con la hoja «Liq» en las mismas celdas de siempre.

La hoja lleva fórmulas vivas que toman los totales de las hojas de detalle: se
puede revisar de dónde sale cada número y seguir trabajando sobre el archivo.
"""

from __future__ import annotations

from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import hoja_liq
from .borrador import Hoja, escribir, guardar, pintar
from .calculo import ALICUOTAS_IVA, MISMO_DINERO
from .lectores import CLASES

NUMERO = '#,##0.00;[Red]-#,##0.00'
NEGRITA = Font(bold=True)
CABECERA = PatternFill("solid", start_color="DCE6F1")
LINEA = Side(style="thin", color="C3CFE4")
BORDE = Border(left=LINEA, right=LINEA, top=LINEA, bottom=LINEA)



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


def _hoja_libro(wb: Workbook, nombre: str, filas: list[dict], quien: str) -> None:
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


def _totales(nombre: str, filas: list[dict]) -> dict[str, str]:
    """En qué celda de la hoja del libro está cada total: {"neto 21": "'Ventas 102026'!G40"}."""
    total = len(filas) + 3
    refs = {"total": f"'{nombre}'!{get_column_letter(6 + 2 * len(ALICUOTAS_IVA) + 6)}{total}"}
    for i, a in enumerate(ALICUOTAS_IVA):
        refs[f"neto {a}"] = f"'{nombre}'!{get_column_letter(7 + 2 * i)}{total}"
        refs[f"iva {a}"] = f"'{nombre}'!{get_column_letter(8 + 2 * i)}{total}"
    return refs


def _filas_movimientos(liq: dict) -> list[list]:
    """Origen, impuesto, tipo, fecha, CUIT, nombre, comprobante, importe, archivo y si se toma en el cálculo."""
    clases = {m["clase"] for m in liq["movimientos"]}
    return [[m["origen"].capitalize(), m["impuesto"], m["tipo"], date.fromisoformat(m["fecha"]) if m["fecha"] else "",
             m["cuit"], m["nombre"], m["numero"], m["importe"], CLASES.get(m["clase"], m["clase"]),
             "SI" if m["origen"] == "organismo" and not (m["impuesto"] == 902 and MISMO_DINERO.get(m["clase"]) in clases) else "NO"]
            for m in liq["movimientos"]]


def _hoja_movimientos(wb: Workbook, liq: dict) -> None:
    hoja = wb.create_sheet("Ret y Per")
    _cabecera(hoja, 1, ["Origen", "Impuesto", "Tipo", "Fecha", "CUIT", "Nombre", "Comprobante", "Importe", "Archivo", "Se toma"])
    for i, valores in enumerate(_filas_movimientos(liq), start=2):
        for c, v in enumerate(valores, start=1):
            _dato(hoja, i, c, v)
        hoja.cell(i, 4).number_format = "dd/mm/yyyy"
        hoja.cell(i, 8).number_format = NUMERO
    for c, ancho in enumerate((12, 10, 14, 12, 14, 44, 24, 16, 40, 9), start=1):
        hoja.column_dimensions[get_column_letter(c)].width = ancho
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = f"A1:J{max(len(liq['movimientos']) + 1, 2)}"


def _liq(liq: dict) -> Hoja:
    """La hoja «Liq», con las fórmulas apuntando a las hojas de detalle de este mismo archivo."""
    mes = liq["periodo"][5:] + liq["periodo"][:4]
    fin = max(len(liq["movimientos"]) + 1, 2)

    def sumar(impuesto, tipo: str) -> str:
        criterio = f'"{impuesto}"' if impuesto == "IVA" else impuesto
        col = lambda c: f"'Ret y Per'!${c}$2:${c}${fin}"  # noqa: E731
        return f'SUMIFS({col("H")},{col("B")},{criterio},{col("C")},"{tipo}",{col("J")},"SI")'
    return hoja_liq.armar(liq, _totales(f"Ventas {mes}", liq["comprobantes"]["ventas"]), _totales(f"Compras {mes}", liq["comprobantes"]["compras"]), sumar)


def libro_para_ver(liq: dict, resultado: dict) -> list[Hoja]:
    """La hoja «Liq» y, atrás, los totales de las de detalle que necesitan sus fórmulas."""
    hoja, libro = _liq(liq), []
    mes = hoja.nombre.removeprefix("Liq ")
    for nombre, clave in (("Ventas", "ventas"), ("Compras", "compras")):
        detalle = Hoja(f"{nombre} {mes}", [])
        totales = {f"neto {a['alicuota']}": a["neto"] for a in resultado[clave]["por_alicuota"]}
        totales |= {f"iva {a['alicuota']}": a["iva"] for a in resultado[clave]["por_alicuota"]} | {"total": resultado[clave]["total"]}
        for cual, ref in _totales(detalle.nombre, liq["comprobantes"][clave]).items():
            detalle.poner(ref.split("!")[1], float(totales.get(cual, 0)))
        libro.append(detalle)
    movimientos = Hoja("Ret y Per", [])
    for i, fila in enumerate(_filas_movimientos(liq), start=2):
        for c, v in enumerate(fila, start=1):
            movimientos.poner(f"{get_column_letter(c)}{i}", v, texto=True)
    return [hoja, *libro, movimientos]


def vista(liq: dict, resultado: dict) -> list[dict]:
    """La hoja «Liq» como la muestra la página, con las fórmulas ya resueltas."""
    return pintar(libro_para_ver(liq, resultado), 1)


def _hoja_controles(wb: Workbook, resultado: dict) -> None:
    h = wb.create_sheet("Controles")
    _cabecera(h, 1, ["Estado", "Control", "Detalle", "Qué hacer"])
    estados = {"ok": "OK", "aviso": "REVISAR", "error": "ERROR"}
    r = 2
    for c in resultado["controles"]:
        for col, v in enumerate((estados[c["nivel"]], c["titulo"], c["detalle"], c["hacer"]), start=1):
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
    for col, ancho in zip("ABCDE", (14, 60, 70, 50, 16)):
        h.column_dimensions[col].width = ancho


def generar(liq: dict, resultado: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    mes = liq["periodo"][5:] + liq["periodo"][:4]
    escribir(wb, _liq(liq))
    _hoja_libro(wb, f"Ventas {mes}", liq["comprobantes"]["ventas"], "Cliente")
    _hoja_libro(wb, f"Compras {mes}", liq["comprobantes"]["compras"], "Proveedor")
    _hoja_movimientos(wb, liq)
    _hoja_controles(wb, resultado)
    return guardar(wb)
