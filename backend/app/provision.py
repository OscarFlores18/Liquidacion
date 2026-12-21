"""Asiento de provisión de IIBB: una hoja por mes con un bloque por cliente, como el Excel del estudio.

Cada bloque reparte la base imponible del mes entre las jurisdicciones con el coeficiente de
Convenio Multilateral y calcula el anticipo con la alícuota. Los datos salen de la liquidación de
cada cliente: base, coeficientes, alícuotas y ajustes de base.
"""

from __future__ import annotations

from openpyxl import Workbook

from . import almacen, calculo
from .borrador import Hoja, escribir, guardar, pintar
from .calculo import JURISDICCIONES

_NOMBRES = {901: "CABA", 902: "BUENOS AIRES", 923: "T.DEL FUEGO A.I.A.S.", 922: "SGO. DEL ESTERO"}


def _rotulo(codigo: int) -> str:
    return f"{codigo}-{_NOMBRES.get(codigo, JURISDICCIONES.get(codigo, '').upper())}"


def del_mes(periodo: str) -> list[dict]:
    """Las liquidaciones de ese mes, con lo que necesita el bloque de cada cliente."""
    salida = []
    for resumen in almacen.liquidaciones():
        if resumen["periodo"] != periodo:
            continue
        liq = almacen.liquidacion(resumen["id"])
        r = calculo.calcular(liq)
        filas = [{"codigo": f["codigo"], "coeficiente": float(f["coeficiente"]), "alicuota": float(f["alicuota"]),
                  "ajuste_base": float(f["ajuste_base"]), "base": float(f["neto"]), "anticipo": float(f["impuesto"] + f["adicional"])}
                 for f in r["iibb"]["filas"]]
        salida.append({"id": liq["id"], "cliente": liq["cliente"], "cuit": liq["cuit"], "base": float(r["base"]),
                       "anticipo": round(sum(f["anticipo"] for f in filas), 2), "filas": filas, "estado": resumen["estado"]})
    return sorted(salida, key=lambda x: x["cliente"].lower())


def meses() -> list[str]:
    """Los meses que tienen al menos una liquidación, del más nuevo al más viejo."""
    return sorted({r["periodo"] for r in almacen.liquidaciones()}, reverse=True)


def hoja(periodo: str, clientes: list[dict]) -> Hoja:
    """La hoja «MMAAAA» del archivo: título con el cliente, encabezado, una fila por jurisdicción y el total."""
    h = Hoja(f"{periodo[5:]}{periodo[:4]}", [23, 21.7, 13, 16.7, 9.1, 22.9])
    fila = 1
    for c in clientes:
        h.poner(f"A{fila}", c["cliente"], "ptitulo", hasta=f"F{fila}")
        for i, texto in enumerate(("Juridiccion", "Total Base Imponible", "COEFICIENTE", "Base Imponible", "Alicuota", "Anticipo del Impuesto Determinado")):
            h.poner(f"{'ABCDEF'[i]}{fila + 1}", texto, "pcab")
        primera = fila + 2
        for r, f in enumerate(c["filas"], start=primera):
            h.poner(f"A{r}", _rotulo(f["codigo"]))
            if r == primera:
                h.poner(f"B{r}", c["base"], formato="dos")
            h.poner(f"C{r}", f["coeficiente"], formato="coef")
            ajuste = f"+{f['ajuste_base']}" if f["ajuste_base"] else ""
            h.poner(f"D{r}", f"=ROUND($B${primera}*C{r},2){ajuste}", formato="pesos")
            h.poner(f"E{r}", round(f["alicuota"] / 100, 6), formato="alic")
            h.poner(f"F{r}", f"=ROUND(D{r}*E{r},2)", formato="pesos")
        total = primera + max(len(c["filas"]), 1)
        h.poner(f"A{total}", "Total", "ptotalc")
        h.poner(f"B{total}", None, "ptotal")
        h.poner(f"C{total}", f"=SUM(C{primera}:C{total - 1})", "ptotal", "coef")
        h.poner(f"D{total}", f"=SUM(D{primera}:D{total - 1})", "ptotal", "pesos")
        h.poner(f"E{total}", None, "ptotal")
        h.poner(f"F{total}", f"=SUM(F{primera}:F{total - 1})", "ptotal", "pesos")
        fila = total + 3
    if not clientes:
        h.poner("A1", f"No hay liquidaciones de {periodo[5:]}/{periodo[:4]}.")
    return h


def vista(periodo: str) -> dict:
    clientes = del_mes(periodo)
    return {"periodo": periodo, "meses": meses(), "clientes": clientes, "hoja": pintar([hoja(periodo, clientes)], 1)[0]}


def excel(periodo: str) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    escribir(wb, hoja(periodo, del_mes(periodo)), logo=False)
    return guardar(wb)
