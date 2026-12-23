"""AGIP: Excel de retenciones y percepciones del mes (Gestión-AR)."""

from __future__ import annotations

import re
from datetime import date

from playwright.sync_api import TimeoutError

from .comun import FalloBot, Pedido, contenido, elegir_cuit, esperar_red, ir, navegador

MESES = ("Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic")
_SIN_DATOS = re.compile(r"no (?:se )?(?:encontr|hay|exist|registr|posee|tiene)|sin (?:datos|resultados|registros|movimientos)", re.I)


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


def bajar(pedido: Pedido) -> None:
    with navegador(pedido) as page:
        pedido.paso("Entrando con Clave Ciudad")
        ir(page, pedido, "https://claveciudad.agip.gob.ar/#")
        esperar_red(page)
        page.click('a:has-text("Clave Ciudad")')
        page.wait_for_selector("input#cuit", state="visible")
        page.fill("input#cuit", re.sub(r"\D", "", pedido.usuario))
        page.fill("input#clave", pedido.clave)
        page.click('a.btn-primary:has-text("Ingresar")')

        pedido.paso(f"Eligiendo el CUIT {pedido.cuit}")
        elegir_cuit(page, "select#cuit_representado", pedido.cuit, "AGIP")
        esperar_red(page)
        page.wait_for_timeout(2000)

        pedido.paso("Abriendo Gestión-AR")
        servicio = page.locator('div.contiene_servicio:has-text("Gestion-AR Agtes. de Recaudacion")')
        for intento in (1, 2, 3):
            pedido.seguir()
            servicio.first.wait_for(timeout=30000)
            servicio.first.scroll_into_view_if_needed()
            servicio.first.locator("a.learn-more").click(force=True)
            try:
                page.wait_for_selector("input#fechaDesdeCo", timeout=20000)
                break
            except TimeoutError:
                # Al elegir el cliente, AGIP vuelve a armar la lista: si justo se apretó, el clic se pierde.
                if intento == 3 or not servicio.first.is_visible():
                    raise
                pedido.paso("AGIP no abrió Gestión-AR: se vuelve a apretar")
        page.wait_for_timeout(2000)

        pedido.paso(f"Consultando {pedido.mes}/{pedido.anio}")
        _elegir_mes(page, "input#fechaDesdeCo", pedido)
        _elegir_mes(page, "input#fechaHastaCo", pedido)
        page.locator('.ladda-label:has-text("Buscar")').first.click(force=True)
        page.wait_for_selector("#divConsultado", timeout=30000)
        page.wait_for_timeout(3000)

        solapas = {s: page.locator(f'#divConsultado a:has-text("{s}")').first for s in ("Retenciones", "Percepciones")}
        # AGIP muestra solo las solapas con movimientos; las otras quedan escondidas.
        a_la_vista = [s for s, link in solapas.items() if link.is_visible()]
        for solapa, link in solapas.items():
            if a_la_vista and solapa not in a_la_vista:
                pedido.paso(f"Sin {solapa.lower()} en el mes")
                pedido.sin_datos.add("agip_ret" if solapa == "Retenciones" else "agip_per")
                continue
            if not link.count():
                pedido.problemas.append(f"AGIP no mostró la solapa {solapa}.")
                continue
            link.evaluate("n => n.click()")
            page.wait_for_timeout(3000)
            boton = page.locator('a:has-text("Descargar Excel"):visible').first
            if not boton.count():
                texto = " ".join(page.locator("#divConsultado").inner_text().split())
                if _SIN_DATOS.search(texto):
                    pedido.paso(f"Sin {solapa.lower()} en el mes")
                    pedido.sin_datos.add("agip_ret" if solapa == "Retenciones" else "agip_per")
                else:
                    pedido.problemas.append(f"AGIP no ofreció el Excel de {solapa} ni avisó que no hay. Decía: «{texto[:160]}».")
                continue
            with page.expect_download(timeout=60000) as descarga:
                boton.click()
            nombre, datos = contenido(descarga.value)
            pedido.bajado(f"AGIP - {solapa} - {nombre}", datos, f"Excel de {solapa}")
