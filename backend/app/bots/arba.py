"""ARBA: «Descarga para Importar» de las deducciones del mes.

Es un ZIP con un TXT por tipo: P percepciones, R retenciones, B bancarias y T tarjetas.
"""

from __future__ import annotations

from .comun import FalloBot, Pedido, contenido, esperar_red, navegador


def bajar(pedido: Pedido) -> list[tuple[str, bytes]]:
    with navegador() as page:
        pedido.paso("Entrando")
        page.goto("https://web.arba.gov.ar/", timeout=60000)
        page.click("a.jsAutogestionIngreso")
        page.wait_for_selector("input#CUIT", state="visible")
        page.fill("input#CUIT", pedido.usuario)
        page.fill("input#clave_Cuit", pedido.clave)
        page.click('button[type="submit"].btn-primary:has-text("Ingresar")')
        esperar_red(page)
        page.click('a.btn-primary:has-text("Ingresá")')

        pedido.paso("Buscando las deducciones de Ingresos Brutos")
        accesos = page.locator('button:has-text("Mis accesos frecuentes")').first
        accesos.wait_for(timeout=60000)
        page.wait_for_timeout(2000)
        accesos.scroll_into_view_if_needed()
        accesos.click(force=True)
        page.wait_for_timeout(1500)
        iibb = page.locator('li[data-nombre="Ingresos Brutos"] a').first
        iibb.scroll_into_view_if_needed()
        iibb.click(force=True)
        page.wait_for_timeout(1500)
        deducciones = page.locator('li[data-nombre="Deducciones informadas por los Agentes de Recaudación"] a').first
        deducciones.scroll_into_view_if_needed()
        with page.context.expect_page() as nueva:
            deducciones.click(force=True)
        hoja = nueva.value
        esperar_red(hoja)

        pedido.paso(f"Consultando {pedido.mes}/{pedido.anio}")
        hoja.locator('a:has-text("Deducciones")').first.click()
        esperar_red(hoja)
        hoja.locator('a:has-text("Descarga para Importar")').first.click()
        esperar_red(hoja)
        hoja.fill('input[name="anio"]', pedido.anio)
        hoja.fill('input[name="mes"]', pedido.mes)
        hoja.click('input[name="Consultar"]')
        esperar_red(hoja)
        hoja.wait_for_timeout(2000)

        boton = hoja.locator('input[name="Descargar archivo"]').first
        if not boton.count():
            raise FalloBot("ARBA no ofreció el archivo para importar: puede no haber deducciones en el mes.")
        with hoja.expect_download(timeout=60000) as descarga:
            boton.click(force=True)
        nombre, datos = contenido(descarga.value)
        pedido.paso("Bajado el archivo de deducciones")
        return [(f"ARBA - {nombre}", datos)]
