import io
import sys
from datetime import datetime
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import almacen, credenciales  # noqa: E402

LIBRO = ["Fecha", "Tipo", "Comprobante", None, "CUIT", "Condición IVA",
         "Neto gravado 21%", "IVA 21%", "Neto gravado 10.5%", "IVA 10.5%", "Neto gravado 27%", "IVA 27%",
         "Neto gravado 2.5%", "IVA 2.5%", "Neto gravado 5%", "IVA 5%", "Retención IVA", "Percepción IVA",
         "Percepción IIBB", "Impuestos internos", "No gravado exento", "Total"]
XUBIO = ["Fecha", "Cuenta", "Concepto", "Comprobante", "Fecha Retención", "Comprobante Retención", "Organización",
         "CUIT", "Modo", "Base Imponible", "Importe"]
AGIP = ["CUIT", "N° Ader", "Razon Social", "N° Certificado", "Norma", "Fecha Percepcion", "Tipo Comprobante",
        "N° Comprobante", "Fecha Comprobante", "Monto Percibido", "Base Calculo"]
ARCA = ["CUIT Agente Ret./Perc.", "Denominación o Razón Social", "Impuesto", "Descripción Impuesto", "Régimen",
        "Descripción Régimen", "Fecha Ret./Perc.", "Número Certificado", "Descripción Operación", "Importe Ret./Perc.",
        "Número Comprobante", "Fecha Comprobante", "Descripción Comprobante"]


def fila_libro(fecha, numero, neto, iva, cuit="30-50000001-5", nombre="EMPRESA UNO SA", no_gravado=0.0):
    return [fecha, "Factura", numero, nombre, cuit, "Responsable Inscripto", neto, iva] + [0.0] * 12 + [no_gravado, neto + iva + no_gravado]


def fila_arba(cuit, fecha, importe, numero=123):
    return [cuit, fecha, "F", "A", "00001", " ", numero, " ", " ", " ", importe]


def a_bytes(wb) -> bytes:
    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()


def libro_iva(quien: str, filas) -> bytes:
    wb = openpyxl.Workbook()
    for _ in range(5):
        wb.active.append(["Informe"])
    wb.active.append([quien if t is None else t for t in LIBRO])
    for f in filas:
        wb.active.append(f)
    wb.active.append([None] * 21 + [sum(f[21] for f in filas)])
    return a_bytes(wb)


def papel(cuit="30-71234567-1", mes=10) -> bytes:
    """Un FO 04-03 chico, con las hojas y celdas donde las tiene el real."""
    wb = openpyxl.Workbook()
    ventas, compras = wb.active, wb.create_sheet("Compras 102026")
    ventas.title = "Ventas 102026"
    liq, per, ret = wb.create_sheet(" Liq 102026"), wb.create_sheet("Per IIBB"), wb.create_sheet("Ret IIBB")
    sir, afip = wb.create_sheet("Sircreb"), wb.create_sheet("Ret y Per AFIP")

    def poner(hoja, fila, columna, valores):
        for i, v in enumerate(valores):
            hoja.cell(fila, columna + i, v)

    poner(ventas, 5, 1, ["Cliente" if t is None else t for t in LIBRO])
    poner(ventas, 6, 1, fila_libro(f"05/{mes}/2026", "A-00001-00000001", 100000.0, 21000.0))
    poner(compras, 5, 1, ["Proveedor" if t is None else t for t in LIBRO])
    poner(compras, 6, 1, fila_libro(f"06/{mes}/2026", "A-00002-00000009", 40000.0, 8400.0))

    poner(per, 6, 1, XUBIO + ["Control AGIP"])
    poner(per, 6, 14, AGIP)
    dia = datetime(2026, mes, 7)
    poner(per, 7, 1, [dia, "Percepción Ingresos Brutos Sufrida", "Ingresos Brutos CABA (Percepción)", "A-1", dia, None,
                      "AGENTE SA", "30-50000001-5", "Sufrida", 1000.0, 45.0])
    poner(per, 8, 1, [dia, "Percepción Ingresos Brutos Sufrida", "Ingresos Brutos CABA (Percepción)", "A-2", dia, None,
                      "OTRO SA", "30-50000002-3", "Sufrida", 1000.0, 70.0])
    # El número de factura tiene 11 dígitos y al lado hay una fecha: no es un renglón de ARBA.
    poner(per, 7, 14, [30500000015, 1, "AGENTE SA", 0, 29, dia, "F", "A0   1234567890", dia, 45.0, 1000.0])
    poner(per, 50, 1, XUBIO)
    poner(per, 50, 14, ["Descarga .txt PIB ARBA"])
    poner(per, 51, 14, fila_arba("30500000015", "2026-10-07", 30.0))
    poner(ret, 16, 1, XUBIO)
    poner(ret, 17, 1, ["Sin Retenciones"])
    poner(sir, 6, 14, ["cuit", "razonSocial", "fechaPresentacion", "importeCR", "importeRecaudado",
                       "coeficienteJurisdiccion", "impRecaudPorJuris", "tipoCuenta", "CBU"])
    poner(sir, 16, 14, ["30500000031", "2026-10-01", " ", " ", "00000", "111111111111111111111", "0", " ", " ", "2", 200.0])
    poner(afip, 7, 1, ARCA)
    poner(afip, 8, 1, ["30500000015", "AGENTE SA", "767", "SICORE IVA", "493", "REG", "07/10/2026", "1", "PERCEPCION", 300.0, "1", "", "FACTURA"])

    for fila, a, b in ((4, "Cliente:", "PRUEBA SRL"), (5, "Cuit:", cuit), (6, "Período:", datetime(2026, 9, 1)),
                       (7, "Vencimiento:", datetime(2026, 11, 13))):
        poner(liq, fila, 1, [a, b])
    poner(liq, 13, 1, ["Jurisdicción", "COEFICIENTE"])
    for fila, codigo, coef, alicuota, anterior in ((14, "901-CABA  (523090)", 0.6, 0.03, 500.0), (15, "901-CABA", "Tpte", 0.02, None),
                                                   (16, "902-BUENOS AIRES (*)", 0.4, 0.015, 0.0), (17, "903-CATAMARCA", None, None, 0.0)):
        poner(liq, fila, 1, [codigo, coef])
        liq.cell(fila, 8, alicuota)
        liq.cell(fila, 15, anterior)
    liq["A44"], liq["D51"], liq["E51"] = "LIQUIDACIÓN IVA", "Ajuste", 0.01
    liq["D56"], liq["E56"], liq["D57"], liq["E57"] = "I párrafo", 100.0, "II párrafo", 50.0
    liq["B60"], liq["D60"], liq["E60"], liq["D61"], liq["E61"] = "Saldo final", "I párrafo", -9999.0, "II párrafo", -8888.0
    return a_bytes(wb)


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    """Cada prueba con su carpeta de datos y sin tocar las credenciales de Windows."""
    monkeypatch.setattr(almacen, "DATOS", tmp_path)
    guardadas: dict = {}
    monkeypatch.setattr(credenciales.keyring, "set_password", lambda s, u, p: guardadas.__setitem__((s, u), p))
    monkeypatch.setattr(credenciales.keyring, "get_password", lambda s, u: guardadas.get((s, u)))
    monkeypatch.setattr(credenciales.keyring, "delete_password", lambda s, u: guardadas.pop((s, u), None))
    return guardadas
