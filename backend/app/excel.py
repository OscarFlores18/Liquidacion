"""Arma el FO 04-03 en Excel, con las hojas y las celdas de la planilla del estudio.

La hoja «Liq» lleva fórmulas vivas que toman los totales de las hojas de detalle: se
puede revisar de dónde sale cada número y seguir trabajando sobre el archivo.
"""

from __future__ import annotations

from openpyxl import Workbook

from . import hoja_liq, hojas_fo
from .borrador import Hoja, escribir, guardar, pintar

Anio = dict[int, tuple[float, float]]


def libro_para_ver(liq: dict, anio: Anio | None = None) -> list[Hoja]:
    """La hoja «Liq» primero y, atrás, las de detalle."""
    detalle, ventas, compras, sumar = hojas_fo.armar(liq, anio)
    return [hoja_liq.armar(liq, ventas, compras, sumar), *detalle]


def _en_orden(libro: list[Hoja]) -> list[Hoja]:
    """El de la planilla: Ventas, Compras, Liq, Per IIBB, Ret IIBB, Sircreb, Ret y Per AFIP."""
    liq, ventas, compras, *resto = libro
    return [ventas, compras, liq, *resto]


def vista(liq: dict, anio: Anio | None = None) -> list[dict]:
    """Las hojas como las muestra la página, con las fórmulas ya resueltas."""
    return pintar(_en_orden(libro_para_ver(liq, anio)))


def generar(liq: dict, anio: Anio | None = None) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for h in _en_orden(libro_para_ver(liq, anio)):
        hoja = escribir(wb, h)
        if h.nombre.startswith(("Ventas", "Compras")):
            hoja.freeze_panes = "A6"
            hoja.print_title_rows = "5:5"
            hoja.auto_filter.ref = f"A5:V{max(5 + len(liq['comprobantes'][h.nombre.split()[0].lower()]), 6)}"
        hoja.page_setup.fitToHeight = 1 if h.nombre.startswith("Liq") else 0
    wb.active = 2
    for hoja in wb.worksheets:
        hoja.sheet_view.tabSelected = hoja.title == wb.active.title
    return guardar(wb)
