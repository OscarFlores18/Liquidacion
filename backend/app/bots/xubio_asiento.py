"""Xubio: carga el asiento de provisión de IIBB del mes (Contabilidad, Asientos Manuales).

Es el mismo asiento que se hacía a mano: Debe «Ingresos Brutos» (4.1.3.14) y Haber «Provisión
Ingresos Brutos» (2.1.3.17) por el anticipo del mes, con fecha del último día y concepto
«Asiento de Provisión de IIBB MM-AAAA». Antes de cargar se fija que no esté: cargarlo dos veces
duplicaría el gasto. Con `guardar=False` llena todo, saca la foto y NO aprieta «Guardar».
"""

from __future__ import annotations

import re
import unicodedata

from playwright.sync_api import Page

from . import xubio
from .comun import FalloBot, Pedido, ir, navegador

LISTA = "https://xubio.com/NXV/contabilidad/asientos-manuales"
NUEVO = "https://xubio.com/NXV/contabilidad/nuevo-asiento"
DEBE, HABER = "Ingresos Brutos", "Provisión Ingresos Brutos"


def concepto(periodo: str) -> str:
    return f"Asiento de Provisión de IIBB {periodo[5:]}-{periodo[:4]}"


def _plano(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)).lower()


def ya_cargado(texto_lista: str, periodo: str) -> str | None:
    """El asiento de provisión de ese mes en la lista de Xubio (lo que se ve en pantalla), si ya está.

    La grilla se lee por columnas: primero las fechas, después los documentos y después los conceptos.
    """
    lineas = [x.strip() for x in texto_lista.splitlines() if x.strip()]
    documentos = [x for x in lineas if re.match(r"Asiento Manual N", x)]
    conceptos = [x for x in lineas[lineas.index(documentos[-1]) + 1:]] if documentos else []
    mes = re.compile(rf"provisi\w*\s+de\s+iibb\s+{periodo[5:]}\s*[-/]\s*{periodo[:4]}")
    for i, c in enumerate(conceptos[: len(documentos)]):
        if mes.search(_plano(c)):
            return documentos[i]
    return None


def _celda(page: Page, columna: str, fila: int, texto: str) -> None:
    page.locator(f"td#AsientoItems_{columna}_{fila}").click()
    page.wait_for_timeout(600)
    page.keyboard.press("Control+A")
    page.keyboard.type(texto, delay=40)
    page.wait_for_timeout(400)


def _cuenta(page: Page, fila: int, nombre: str) -> None:
    """Elige la cuenta exacta del desplegable. Nunca «Crear Cuenta»."""
    _celda(page, "CuentaID", fila, nombre)
    opcion = page.locator("td").filter(has_text=re.compile(rf"^\s*{re.escape(nombre)}\s*$")).locator("visible=true").first
    try:
        opcion.wait_for(timeout=15000)
    except Exception as e:
        raise FalloBot(f"Xubio no tiene la cuenta «{nombre}» en esta empresa: cargá el asiento a mano o creá la cuenta.") from e
    opcion.click()
    page.wait_for_timeout(800)


def _importe(valor: float) -> str:
    return f"{valor:.2f}"


def cargar(pedido: Pedido, importe: float, guardar: bool) -> str:
    """Devuelve qué pasó: el número del asiento cargado, o que ya estaba, o que quedó listo sin guardar."""
    if importe <= 0:
        raise FalloBot("El anticipo del mes es 0: no hay provisión para cargar.")
    texto = concepto(pedido.periodo)
    with navegador(pedido) as page:
        xubio._entrar(page, pedido)
        xubio._elegir_empresa(page, pedido)

        pedido.paso("Fijándose si el asiento ya está en Xubio")
        ir(page, pedido, LISTA)
        buscador = page.locator("input.TOOLBARTooltipSearch").first
        buscador.wait_for(timeout=30000)
        rechazar = page.locator("#onetrust-reject-all-handler")
        if rechazar.is_visible():
            rechazar.click()
        buscador.click(force=True)
        page.keyboard.type("IIBB", delay=40)
        page.keyboard.press("Enter")
        page.wait_for_timeout(5000)
        previo = ya_cargado(page.locator("body").inner_text(), pedido.periodo)
        if previo:
            return f"Ya estaba cargado en Xubio: {previo}. No se cargó de nuevo."

        pedido.paso("Llenando el asiento nuevo")
        ir(page, pedido, NUEVO)
        page.locator("td#AsientoItems_CuentaID_1").wait_for(timeout=30000)
        dia, mes, anio = pedido.hasta.split("/")
        for campo, valor in (("day", dia), ("month", mes), ("year", anio)):
            caja = page.locator(f"div[name='wdg_Fecha'] input[name='{campo}']").first
            caja.fill(valor)
            caja.dispatch_event("change")
            caja.press("Tab")
            page.wait_for_timeout(300)
        page.locator("div[name='wdg_Descripcion'] input").first.fill(texto)

        _cuenta(page, 1, DEBE)
        _celda(page, "M_ImporteMonTransaccionDebe", 1, _importe(importe))
        _celda(page, "Descripcion", 1, texto)
        page.locator("input.addItem").first.click()
        page.wait_for_timeout(1000)
        _cuenta(page, 2, HABER)
        _celda(page, "M_ImporteMonTransaccionHaber", 2, _importe(importe))
        _celda(page, "Descripcion", 2, texto)
        page.locator("div[name='wdg_Descripcion'] input").first.click()  # cierra la última celda
        page.wait_for_timeout(1500)

        # Antes de guardar: la fecha del último día del mes y que balancee por el importe del mes.
        fecha = [page.locator(f"div[name='wdg_Fecha'] input[name='{c}']").first.input_value() for c in ("day", "month", "year")]
        if [x.zfill(2) for x in fecha] != [dia, mes, anio]:
            pedido.fotografiar(page)
            raise FalloBot(f"Xubio no tomó la fecha {pedido.hasta} (quedó {'/'.join(fecha)}). No se guardó.")
        debe = page.locator("div[name='wdg_TotalDebe'] input").first.input_value()
        diferencia = page.locator("div[name='wdg_Diferencia'] input").first.input_value()
        if _importe(importe) not in debe.replace(",", "") or diferencia.replace(",", "") not in ("0.00", "0"):
            pedido.fotografiar(page)
            raise FalloBot(f"El asiento no quedó bien armado (debe {debe}, diferencia {diferencia}). No se guardó.")
        pedido.fotografiar(page)
        if not guardar:
            return f"Prueba: el asiento quedó armado por {_importe(importe)} y no se guardó."

        pedido.paso("Guardando el asiento")
        page.locator("button:has-text('Guardar'), input[value='Guardar'], a:has-text('Guardar')").first.click()
        titulo = page.locator("text=/Asiento Manual N° \\d+/").first
        titulo.wait_for(timeout=60000)
        numero = re.search(r"Asiento Manual N° \d+", titulo.inner_text())
        pedido.fotografiar(page)
        return f"Cargado en Xubio: {numero[0] if numero else 'asiento manual'} ({texto})."
