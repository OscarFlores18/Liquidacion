"""AGIP: Excel de retenciones y percepciones del mes (Gestión-AR)."""

from __future__ import annotations

from datetime import date

from .comun import FalloBot, Pedido, contenido, esperar_red, navegador

MESES = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")


def _elegir_mes(page, campo: str, pedido: Pedido) -> None:
    page.click(campo)
    calendario = page.locator("div.datepicker-months:visible")
    calendario.wait_for(timeout=10000)
    # El calendario abre en el año actual: para liquidar diciembre en enero hay que retroceder.
    if int(pedido.anio) != date.today().year:
        for _ in range(10):
            if calendario.locator(".datepicker-switch").inner_text().strip() == pedido.anio:
                break
            calendario.locator(".prev").click()
            page.wait_for_timeout(200)
        else:
            raise FalloBot(f"No se pudo elegir el año {pedido.anio} en el calendario de AGIP.")
    calendario.locator(f'span.month:text-is("{MESES[int(pedido.mes) - 1]}")').click(force=True)
    page.wait_for_timeout(1000)


def bajar(pedido: Pedido) -> list[tuple[str, bytes]]:
    archivos = []
    with navegador() as page:
        pedido.paso("Entrando con Clave Ciudad")
        page.goto("https://claveciudad.agip.gob.ar/#", timeout=60000)
        esperar_red(page)
        page.click('a:has-text("Clave Ciudad")')
        page.wait_for_selector("input#cuit", state="visible")
        page.fill("input#cuit", pedido.usuario)
        page.fill("input#clave", pedido.clave)
        page.click('a.btn-primary:has-text("Ingresar")')

        pedido.paso(f"Eligiendo el CUIT {pedido.cuit}")
        page.wait_for_selector("select#cuit_representado", state="visible", timeout=60000)
        page.wait_for_timeout(1000)
        page.select_option("select#cuit_representado", value=pedido.cuit)
        esperar_red(page)
        page.wait_for_timeout(2000)

        pedido.paso("Abriendo Gestión-AR")
        servicio = page.locator('div.contiene_servicio:has-text("Gestion-AR Agtes. de Recaudacion")')
        servicio.first.wait_for(timeout=30000)
        servicio.first.scroll_into_view_if_needed()
        servicio.first.locator("a.learn-more").click(force=True)
        page.wait_for_selector("input#fechaDesdeCo", timeout=30000)
        page.wait_for_timeout(2000)

        pedido.paso(f"Consultando {pedido.mes}/{pedido.anio}")
        _elegir_mes(page, "input#fechaDesdeCo", pedido)
        _elegir_mes(page, "input#fechaHastaCo", pedido)
        page.locator('.ladda-label:has-text("Buscar")').first.click(force=True)
        page.wait_for_selector("#divConsultado", timeout=30000)
        page.wait_for_timeout(3000)

        for solapa in ("Retenciones", "Percepciones"):
            link = page.locator(f'#divConsultado a:has-text("{solapa}")').first
            if not link.count():
                pedido.paso(f"No aparece la solapa {solapa}")
                continue
            link.evaluate("n => n.click()")
            page.wait_for_timeout(3000)
            boton = page.locator('a:has-text("Descargar Excel"):visible').first
            if not boton.count():
                pedido.paso(f"No ofrece el Excel de {solapa}: puede no haber en el mes")
                continue
            with page.expect_download(timeout=60000) as descarga:
                boton.click()
            nombre, datos = contenido(descarga.value)
            archivos.append((f"AGIP - {solapa} - {nombre}", datos))
            pedido.paso(f"Bajado el Excel de {solapa}")
    return archivos
