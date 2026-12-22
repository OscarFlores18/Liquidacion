"""Xubio: carga el asiento de provisión de IIBB del mes (Contabilidad, Asientos Manuales).

Es el mismo asiento que se hacía a mano: Debe «Ingresos Brutos» (4.1.3.14) y Haber «Provisión
Ingresos Brutos» (2.1.3.17) por el anticipo del mes, con fecha del último día y concepto
«Asiento de Provisión de IIBB MM-AAAA». Antes de cargar se fija que no esté: cargarlo dos veces
duplicaría el gasto. Con `guardar=False` es una prueba: llena todo, saca la foto y no guarda.

También baja el Libro IVA Ventas del mes de cada cliente: de ahí sale la base imponible de la provisión.
"""

from __future__ import annotations

import re
import unicodedata

from playwright.sync_api import Page

from . import xubio
from .comun import FalloBot, Pedido, explicar, ir, navegador, ventana_cerrada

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


def _pesos(valor: float) -> str:
    return f"{valor:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _ya_cargado(page: Page, pedido: Pedido) -> str | None:
    pedido.paso(f"{pedido.cliente}: fijándose si el asiento ya está en Xubio")
    ir(page, pedido, LISTA)
    buscador = page.locator("input.TOOLBARTooltipSearch").first
    xubio._esperar_pantalla(page, pedido, buscador, "los Asientos Manuales")
    buscador.wait_for(timeout=30000)
    rechazar = page.locator("#onetrust-reject-all-handler")
    if rechazar.is_visible():
        rechazar.click()
    buscador.click(force=True)
    page.keyboard.type("IIBB", delay=40)
    page.keyboard.press("Enter")
    page.wait_for_timeout(5000)
    return ya_cargado(page.locator("body").inner_text(), pedido.periodo)


def _llenar(page: Page, pedido: Pedido, importe: float) -> None:
    """Llena el asiento manual nuevo con lo del Excel, casilla por casilla, despacio para que se vea."""
    texto = concepto(pedido.periodo)
    pedido.paso(f"{pedido.cliente}: llenando el asiento con lo del Excel")
    ir(page, pedido, NUEVO)
    xubio._esperar_pantalla(page, pedido, page.locator("td#AsientoItems_CuentaID_1"), "el asiento nuevo")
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
    fecha = [page.locator(f"div[name='wdg_Fecha'] input[name='{c}']").first.input_value() for c in ("day", "month", "year")]
    if [x.zfill(2) for x in fecha] != [dia, mes, anio]:
        raise FalloBot(f"Xubio no tomó la fecha {pedido.hasta} (quedó {'/'.join(fecha)}).")
    debe = page.locator("div[name='wdg_TotalDebe'] input").first.input_value()
    diferencia = page.locator("div[name='wdg_Diferencia'] input").first.input_value()
    if _importe(importe) not in debe.replace(",", "") or diferencia.replace(",", "") not in ("0.00", "0"):
        raise FalloBot(f"El asiento no quedó bien armado (debe {debe}, diferencia {diferencia}).")


def _guardar(page: Page, pedido: Pedido) -> str:
    """Aprieta «Guardar» y espera el número que le pone Xubio al asiento."""
    pedido.paso(f"{pedido.cliente}: guardando el asiento")
    page.locator("a#_onSave").first.click()
    titulo = page.locator("text=/Asiento Manual N° *\\d+/").first
    try:
        titulo.wait_for(timeout=60000)
    except Exception as e:
        # Puede haber guardado sin mostrar el número: se busca en la lista antes de decir que no.
        quedo = _ya_cargado(page, pedido)
        if quedo:
            return quedo
        raise FalloBot("Se apretó «Guardar» pero el asiento no aparece en Xubio: fijate en Asientos Manuales qué pasó.") from e
    numero = re.search(r"Asiento Manual N° *\d+", titulo.inner_text())
    return numero[0] if numero else "Asiento Manual"


def subir(pedido: Pedido, bloques: list[dict], guardar: bool, al_terminar) -> None:
    """Entra una vez y, cliente por cliente, se para en su empresa y llena el asiento; con `guardar`, lo guarda.

    Si el asiento del mes ya está, no se carga otro. `al_terminar(id, estado, detalle, ya, foto)` se llama
    con cada uno, salga bien o mal.
    """
    with navegador(pedido) as page:
        page.on("dialog", lambda d: d.accept())  # «¿salir sin guardar?» en la prueba: sí
        xubio._entrar(page, pedido)
        for b in bloques:
            pedido.seguir()
            pedido.cliente, pedido.cuit = b["cliente"], b["cuit"]
            ya, foto = None, None
            try:
                xubio._elegir_empresa(page, pedido)
                ya = _ya_cargado(page, pedido)
                if guardar and ya:
                    al_terminar(b["id"], "error", f"Ya estaba cargado en Xubio ({ya}): no se cargó otro.", ya, None)
                    continue
                _llenar(page, pedido, b["anticipo"])
                if guardar:
                    numero = _guardar(page, pedido)
                    foto = page.screenshot(type="jpeg", quality=75, full_page=True)
                    al_terminar(b["id"], "ok", f"Cargado en Xubio: {numero}, por $ {_pesos(b['anticipo'])}.", numero, foto)
                else:
                    foto = page.screenshot(type="jpeg", quality=75, full_page=True)
                    al_terminar(b["id"], "ok", f"Quedó llenado por $ {_pesos(b['anticipo'])} y no se guardó.", ya, foto)
            except Exception as e:
                if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                    raise
                try:
                    foto = page.screenshot(type="jpeg", quality=75, full_page=True)
                except Exception:  # noqa: BLE001 - sin foto, se sigue con el resto
                    pass
                al_terminar(b["id"], "error", explicar(e, pedido.ultimo_paso), ya, foto)


def bajar_ventas(pedido: Pedido, clientes: list[dict], al_terminar) -> None:
    """Entra una vez y baja el Libro IVA Ventas del mes de cada cliente. Solo consulta.

    `al_terminar(id, nombre, datos | None, error)`: sin datos y sin error es que no hubo ventas.
    """
    with navegador(pedido) as page:
        xubio._entrar(page, pedido)
        for c in clientes:
            pedido.seguir()
            pedido.cliente, pedido.cuit = c["nombre"], c["cuit"]
            pedido.bajados.clear()
            pedido.sin_datos.clear()
            try:
                xubio._elegir_empresa(page, pedido)
                xubio._libro(page, pedido, "Ventas")
                if pedido.bajados:
                    nombre, datos = pedido.bajados[-1]
                    al_terminar(c["id"], nombre, datos, "")
                else:
                    al_terminar(c["id"], "", None, "")
            except Exception as e:
                if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                    raise
                al_terminar(c["id"], "", None, explicar(e, pedido.ultimo_paso))
