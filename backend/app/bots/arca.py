"""ARCA: Mis Retenciones (IVA) y, en SIFERE Web, las recaudaciones de SIRCREB y SIRTAC."""

from __future__ import annotations

import re
import time

from playwright.sync_api import Error, Page

from .comun import ESPERA_PERSONA_MS, FalloBot, Pedido, contenido, esperar_red, navegador

ESPERA_INGRESO_S = 60
_ERROR_INGRESO = re.compile(
    r"incorrect|inv[aá]lid|no existe|no es v[aá]lid|bloquead|inhabilitad|vencid|no se pudo|error|intent[aeá]", re.I)
_PIDE_PERSONA = re.compile(
    r"robot|captcha|verific[aá]|c[oó]digo de|segundo factor|token|cambi(?:ar|o) (?:tu|de|la) (?:clave|contrase)|"
    r"nueva clave|modificar clave|t[eé]rminos y condiciones|datos de contacto", re.I)
# Lo que se ve en la pantalla de ingreso. Nunca lee el valor de un campo: ahí está la clave.
_PANTALLA = r"""() => {
  const visible = (e) => !!e.getClientRects().length;
  const limpio = (t) => (t || '').replace(/\s+/g, ' ').trim();
  return {
    avisos: [...document.querySelectorAll('[role=alert], .alert, [class*=error], [class*=mensaje], [id*=msg i], .text-danger')]
      .filter(visible).map((e) => limpio(e.innerText)).filter((t) => t && t.length < 300),
    captcha: [...document.querySelectorAll('iframe, img')].some((e) => visible(e) && /captcha|challenges\.cloudflare/i.test(e.src + e.id)),
    texto: limpio(document.body && document.body.innerText).slice(0, 600),
    ingreso: location.host.startsWith('auth.'),
  };
}"""


def _esperar(page: Page, pedido: Pedido, selector: str) -> None:
    """Espera la próxima pantalla del ingreso y, si no llega, dice qué mostraba ARCA."""
    inicio, avisado = time.monotonic(), False
    while True:
        pedido.seguir()
        try:
            page.locator(selector).first.wait_for(timeout=2000)
            return
        except Error:
            if page.is_closed():
                raise
        try:
            pantalla = page.evaluate(_PANTALLA)
        except Error:  # Justo está cambiando de página.
            if page.is_closed():
                raise
            continue
        malo = next((a for a in pantalla["avisos"] if _ERROR_INGRESO.search(a)), None)
        pide = pantalla["captcha"] or bool(_PIDE_PERSONA.search(pantalla["texto"]))
        if malo and pantalla["ingreso"] and not pide:
            raise FalloBot(f"ARCA no dejó entrar: «{malo}». Revisá el usuario y la clave fiscal en Clientes.")
        if pide and not avisado:
            avisado = True
            que = "un captcha" if pantalla["captcha"] else "un paso extra"
            pedido.paso(f"Pide {que}: completalo en la ventana de Chrome, sin cerrarla. El bot espera 5 minutos y sigue solo")
        if time.monotonic() - inicio > (ESPERA_PERSONA_MS / 1000 if pide else ESPERA_INGRESO_S):
            raise FalloBot(f"No se pudo entrar a ARCA. La pantalla decía: «{pantalla['texto'][:200]}».")


def _entrar(page: Page, pedido: Pedido) -> None:
    pedido.paso("Entrando")
    page.goto("https://auth.afip.gob.ar/contribuyente_/login.xhtml", timeout=60000)
    page.fill("id=F1:username", pedido.usuario)
    page.click("id=F1:btnSiguiente")
    _esperar(page, pedido, "id=F1:password")
    page.fill("id=F1:password", pedido.clave)
    page.click("id=F1:btnIngresar")
    _esperar(page, pedido, "#buscadorInput")
    page.wait_for_timeout(1000)


def _servicio(page: Page, nombre: str) -> Page:
    """Abre un servicio desde el buscador del portal."""
    buscador = page.locator("#buscadorInput")
    buscador.click()
    buscador.fill("")
    page.keyboard.type(nombre, delay=50)
    page.wait_for_timeout(1500)
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(300)
    with page.context.expect_page() as nueva:
        page.keyboard.press("Enter")
    esperar_red(nueva.value)
    return nueva.value


def _mis_retenciones(page: Page, pedido: Pedido) -> list[tuple[str, bytes]]:
    pedido.paso("Abriendo Mis Retenciones")
    hoja = _servicio(page, "Mis Retenciones")
    aqui = hoja.locator('button:has-text("click aquí"), button:has-text("Click aquí")').first
    if aqui.count() and aqui.is_visible():
        aqui.click()
        esperar_red(hoja)
    archivos = []
    for codigo, nombre in (("216", "SIRE-IVA"), ("767", "SICORE-IVA")):
        pedido.paso(f"Consultando {nombre}")
        hoja.wait_for_selector("select#cuitRetenido", timeout=30000)
        hoja.select_option("select#cuitRetenido", value=pedido.cuit)
        hoja.wait_for_timeout(1000)
        hoja.select_option("select#impuestos", value=codigo)
        hoja.wait_for_timeout(500)
        for campo, valor in (("fechaRetencionDesde", pedido.desde), ("fechaRetencionHasta", pedido.hasta)):
            hoja.locator(f'input[name="{campo}"]').fill(valor.replace("/", ""))
        hoja.click('input[value="Consultar"]')
        esperar_red(hoja)
        hoja.wait_for_timeout(2000)
        exportar = hoja.locator('a:has-text("Exportar a Excel")').first
        if exportar.count() and exportar.is_visible():
            with hoja.expect_download(timeout=60000) as descarga:
                exportar.click()
            original, datos = contenido(descarga.value)
            archivos.append((f"ARCA - {nombre} - {original}", datos))
            pedido.paso(f"Bajado {nombre}")
        else:
            pedido.paso(f"Sin datos de {nombre} en el mes")
            hoja.locator('input[value="Volver"], button:has-text("Volver")').first.click(force=True)
            esperar_red(hoja)
    hoja.close()
    return archivos


def _sifere(hoja: Page, pedido: Pedido, ente: str, href: str, exportar: str) -> tuple[str, bytes] | None:
    pedido.paso(f"Consultando {ente}")
    hoja.locator('a:has-text("DEDUCCIONES")').first.hover()
    hoja.wait_for_timeout(600)
    hoja.locator(f'a[href="{href}"]').first.click()
    hoja.wait_for_selector("select#mesDesdeStr", timeout=30000)
    for lado in ("Desde", "Hasta"):
        hoja.select_option(f"select#mes{lado}Str", value=pedido.mes)
        hoja.select_option(f"select#anio{lado}Str", value=pedido.anio)
    hoja.click('input[type="submit"][value="Buscar"]')
    esperar_red(hoja)
    hoja.wait_for_timeout(2000)
    detalle = hoja.locator('img[title="Ver Retenciones y Coeficientes"], img[title="Ver Retenciones"]').first
    if not detalle.count() or not detalle.is_visible():
        pedido.paso(f"{ente}: sin recaudaciones en el mes")
        return None
    detalle.click(force=True)
    esperar_red(hoja)
    hoja.wait_for_timeout(2000)
    hoja.locator('a:has-text("Utilitarios")').first.hover()
    hoja.wait_for_timeout(800)
    boton = hoja.locator(exportar).first
    if not boton.count():
        raise FalloBot(f"{ente}: no apareció el botón para exportar en SIFERE Web.")
    with hoja.expect_download(timeout=60000) as descarga:
        try:
            boton.click(force=True, timeout=10000)
        except Exception:
            # Si el menú lo deja tapado, el click se dispara sobre el elemento.
            boton.dispatch_event("click")
    nombre, datos = contenido(descarga.value)
    pedido.paso(f"Bajado {ente}")
    return f"{ente} - {nombre}", datos


def bajar(pedido: Pedido) -> list[tuple[str, bytes]]:
    with navegador() as page:
        _entrar(page, pedido)
        archivos = _mis_retenciones(page, pedido)

        pedido.paso("Abriendo SIFERE Web")
        hoja = _servicio(page, "Sifere web - consultas")
        elegir = hoja.locator("select#selectedCuit")
        if elegir.count():
            elegir.select_option(value=pedido.cuit)
            hoja.wait_for_timeout(500)
            hoja.click('input[type="submit"][value="Seleccionar"]')
            esperar_red(hoja)
        for ente, href, boton in (
            ("SIRCREB", "srbPadron.do?method=buscarIn",
             'a[onclick*="printPdf"], img[title*="pdf" i], a:has-text("Generar PDF"), a:has-text("PDF")'),
            ("SIRTAC", "srtPadron.do?method=buscarIn",
             'a[onclick*="printXls"], a[href*="printXls"], a[onclick*="xls" i], a[href*="xls" i], '
             'img[title*="excel" i], img[title*="xls" i], a:has-text("Excel"), a:has-text("Exportar")'),
        ):
            archivo = _sifere(hoja, pedido, ente, href, boton)
            if archivo:
                archivos.append(archivo)
        return archivos
