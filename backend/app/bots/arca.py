"""ARCA: Mis Retenciones (IVA) y, en SIFERE Web, las recaudaciones de SIRCREB y SIRTAC, lo de SIRCAR y las jurisdicciones del padrón."""

from __future__ import annotations

import re
import time
from urllib.parse import urljoin

from playwright.sync_api import Error, Page

from ..lectores import fecha, numero
from ..periodos import mes_anterior
from .comun import ESPERA_PERSONA_MS, FalloBot, Pedido, a_https, mostrar_ventana, caida, contenido, elegir_cuit, esperar_alguno, esperar_red, ir, navegador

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
            mostrar_ventana(page, pedido)
        if time.monotonic() - inicio > (ESPERA_PERSONA_MS / 1000 if pide else ESPERA_INGRESO_S):
            raise FalloBot(f"No se pudo entrar a ARCA. La pantalla decía: «{pantalla['texto'][:200]}».")


def _entrar(page: Page, pedido: Pedido) -> None:
    pedido.paso("Entrando")
    ir(page, pedido, "https://auth.afip.gob.ar/contribuyente_/login.xhtml")
    # El campo es numérico: con los guiones del CUIT, Chrome no deja escribir.
    page.fill("id=F1:username", re.sub(r"\D", "", pedido.usuario))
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


def _version_anterior(hoja: Page, pedido: Pedido) -> Page:
    """Mis Retenciones abre en la versión nueva, que no deja elegir al cliente: hay que pasar a la anterior."""
    for _ in range(3):
        # Puede abrir en la misma pestaña o en otra.
        hoja = hoja.context.pages[-1]
        aqui = hoja.locator("button, a, span, [role=button]").filter(has_text=re.compile(r"^\s*click aqu[ií]\s*$", re.I)).last
        cual = esperar_alguno(hoja, pedido, hoja.locator("select#cuitRetenido"), aqui)
        if cual == 0:
            return hoja
        if cual is None:
            break
        pedido.paso("Pasando a la versión anterior de Mis Retenciones")
        aqui.click()
        hoja.wait_for_timeout(3000)
        esperar_red(hoja)
    raise FalloBot("No se pudo pasar a la versión anterior de Mis Retenciones, que es donde se elige el cliente. "
                   "ARCA pudo haberla sacado.")


def _mis_retenciones(page: Page, pedido: Pedido) -> None:
    pedido.paso("Abriendo Mis Retenciones")
    hoja = _version_anterior(_servicio(page, "Mis Retenciones"), pedido)

    def consultar(codigo: str, nombre: str, clase: str) -> None:
        pedido.paso(f"Consultando {nombre}")
        elegir_cuit(hoja, "select#cuitRetenido", pedido.cuit, "ARCA (Mis Retenciones)")
        hoja.wait_for_timeout(1000)
        hoja.select_option("select#impuestos", value=codigo)
        hoja.wait_for_timeout(500)
        for campo, valor in (("fechaRetencionDesde", pedido.desde), ("fechaRetencionHasta", pedido.hasta)):
            hoja.locator(f'input[name="{campo}"]').fill(valor.replace("/", ""))
        hoja.click('input[value="Consultar"]')
        esperar_red(hoja)
        exportar = hoja.locator('a:has-text("Exportar a Excel")').first
        volver = hoja.locator('input[value="Volver"], button:has-text("Volver")').first
        # Hasta que no aparece uno de los dos no se sabe si hubo: «todavía no cargó» no es «no hay datos».
        if esperar_alguno(hoja, pedido, exportar, volver) is None:
            raise FalloBot(f"ARCA no terminó de mostrar {nombre}: puede estar lenta. Probá de nuevo.")
        hoja.wait_for_timeout(1500)
        if exportar.is_visible():
            with hoja.expect_download(timeout=60000) as descarga:
                exportar.click()
            original, datos = contenido(descarga.value)
            pedido.bajado(f"ARCA - {nombre} - {original}", datos, nombre)
        else:
            pedido.paso(f"Sin datos de {nombre} en el mes")
            pedido.sin_datos.add(clase)
            volver.click(force=True)
            esperar_red(hoja)

    for codigo, nombre, clase in (("216", "SIRE-IVA", "arca_sire"), ("767", "SICORE-IVA", "arca")):
        pedido.intentar(nombre, hoja, lambda c=codigo, n=nombre, k=clase: consultar(c, n, k))
    hoja.close()


def _seguir(hoja: Page, pedido: Pedido) -> None:
    """Espera la pantalla siguiente de SIFERE."""
    hoja.wait_for_timeout(1500)
    a_https(hoja, pedido)
    esperar_red(hoja)


def _sifere(hoja: Page, pedido: Pedido, ente: str, href: str, exportar: str) -> None:
    pedido.paso(f"Consultando {ente}")
    hoja.locator('a:has-text("DEDUCCIONES")').first.hover()
    hoja.wait_for_timeout(600)
    hoja.locator(f'a[href="{href}"]').first.click()
    if esperar_alguno(hoja, pedido, hoja.locator("select#mesDesdeStr")) is None:
        raise FalloBot("SIFERE Web no mostró el formulario de la consulta. Puede estar lento: probá de nuevo.")
    for lado in ("Desde", "Hasta"):
        hoja.select_option(f"select#mes{lado}Str", value=pedido.mes)
        hoja.select_option(f"select#anio{lado}Str", value=pedido.anio)
    hoja.click('input[type="submit"][value="Buscar"]')
    _seguir(hoja, pedido)
    hoja.wait_for_timeout(2000)
    detalle = hoja.locator('img[title="Ver Retenciones y Coeficientes"], img[title="Ver Retenciones"]').first
    if not detalle.count() or not detalle.is_visible():
        pedido.paso(f"{ente}: no muestra recaudaciones en el mes")
        return
    detalle.click(force=True)
    _seguir(hoja, pedido)
    hoja.wait_for_timeout(2000)
    hoja.locator('a:has-text("Utilitarios")').first.hover()
    hoja.wait_for_timeout(800)
    boton = hoja.locator(exportar).first
    if not boton.count():
        raise FalloBot("No apareció el botón para exportar en SIFERE Web.")
    with hoja.expect_download(timeout=60000) as descarga:
        try:
            boton.click(force=True, timeout=10000)
        except Exception:
            # Si el menú lo deja tapado, el click se dispara sobre el elemento.
            boton.dispatch_event("click")
    nombre, datos = contenido(descarga.value)
    pedido.bajado(f"{ente} - {nombre}", datos, ente)


# Los desplegables del resumen se reconocen por lo que ofrecen: jurisdicción, mes y año (desde y hasta).
_DESPLEGABLES = r"""els => els.map((e, i) => {
  const t = [...e.options].map((o) => o.text.trim());
  const es = t.some((x) => /^9[0-2]\d\b/.test(x)) ? 'jurisdiccion' : t.some((x) => /^20\d\d$/.test(x)) ? 'anio' : t.some((x) => /^12$/.test(x)) ? 'mes' : '';
  return {i, es, opciones: [...e.options].map((o) => [o.value, o.text.trim()])};
})"""
_FILAS_DDJJ = r"""() => [...document.querySelectorAll('tr')]
  .map((f) => [...f.cells].map((c) => c.innerText.trim())).filter((f) => f.length >= 3 && /^20\d{4}$/.test(f[0]))"""


def leer_ddjj(filas: list[list[str]]) -> dict[str, float]:
    """Anticipo, saldo a favor del fisco y saldo a favor del contribuyente: {"202609": 1234567.0}."""
    salida = {}
    for anticipo, fisco, contribuyente, *_ in filas:
        a_pagar, a_favor = numero(fisco), numero(contribuyente)
        if a_pagar is None or a_favor is None:
            raise FalloBot("SIFERE mostró el resumen de declaraciones con un formato que no se reconoce.")
        salida[anticipo] = round(a_favor - a_pagar, 2)
    return salida


def _saldos(hoja: Page, pedido: Pedido) -> None:
    """Resumen de DDJJs y Pagos: con cuánto a favor cerró el mes anterior en cada jurisdicción. Solo consulta."""
    pedido.paso("Abriendo el Resumen de DDJJs y Pagos")
    hoja.locator("a").filter(has_text=re.compile(r"^\s*SIFERE\s*$")).first.hover()
    hoja.wait_for_timeout(600)
    hoja.locator("a").filter(has_text=re.compile(r"Resumen de DDJJ", re.I)).first.click()
    if esperar_alguno(hoja, pedido, hoja.locator("select").filter(has=hoja.locator("option", has_text=re.compile(r"^\s*9[0-2]\d\b")))) is None:
        raise FalloBot("SIFERE Web no mostró el Resumen de DDJJs y Pagos. Puede estar lento: probá de nuevo.")
    anterior = mes_anterior(pedido.periodo)
    for codigo in pedido.jurisdicciones:
        pedido.paso(f"Consultando las declaraciones de la jurisdicción {codigo}")
        desplegables = hoja.locator("select").evaluate_all(_DESPLEGABLES)

        def elegir(cual: str, orden: int, buscado: str) -> bool:
            d = [x for x in desplegables if x["es"] == cual][orden]
            valor = next((v for v, t in d["opciones"] if t.startswith(buscado)), None)
            if valor is None:
                return False
            hoja.locator("select").nth(d["i"]).select_option(value=valor)
            return True
        if not elegir("jurisdiccion", 0, str(codigo)):
            pedido.problemas.append(f"El cliente no figura en la jurisdicción {codigo} en SIFERE: cargá su saldo anterior a mano.")
            continue
        # Hasta el mes que se liquida: así también se sabe si ya se presentó.
        for orden, periodo in enumerate((anterior, pedido.periodo)):
            if not elegir("anio", orden, periodo[:4]) or not elegir("mes", orden, periodo[5:]):
                raise FalloBot(f"SIFERE no deja elegir el mes {periodo[5:]}/{periodo[:4]} en el resumen de declaraciones.")
        hoja.locator('input[value="Buscar"], button:has-text("Buscar")').first.click()
        _seguir(hoja, pedido)
        titulo = hoja.get_by_text(re.compile(rf"\[\s*Jurisdicci\S+ {codigo}\b")).first
        nada = hoja.get_by_text(re.compile(r"no (se encontraron|existen|hay|posee|registra)", re.I)).first
        cual = esperar_alguno(hoja, pedido, titulo, nada)
        if cual is None:
            raise FalloBot(f"SIFERE no terminó de mostrar las declaraciones de la jurisdicción {codigo}. Probá de nuevo.")
        pedido.ddjj[codigo] = leer_ddjj(hoja.evaluate(_FILAS_DDJJ)) if cual == 0 else {}


_FILAS_PADRON = r"""() => [...document.querySelectorAll('#Jurisdicciones tbody tr')].map((f) => [...f.cells].map((c) => c.textContent.trim()))"""


def leer_padron(filas: list[list[str]]) -> dict[int, tuple[str | None, str | None]]:
    """«921 - Santa Fe», fecha de inicio y de cese: {921: ("2026-11-01", None)}."""
    return {int(f[0][:3]): (fecha(f[1]), fecha(f[2])) for f in filas if len(f) >= 3 and re.match(r"9[0-2]\d\b", f[0])}


def _padron(hoja: Page, pedido: Pedido) -> None:
    """En qué jurisdicciones está dado de alta el cliente, según el Padrón Web. Solo consulta."""
    pedido.paso("Consultando las jurisdicciones del Padrón Web")
    hoja.goto(urljoin(hoja.url, "pwContribuyente.do?method=detalle"), timeout=60000)
    _seguir(hoja, pedido)
    # La tabla está en la página aunque la sección venga cerrada.
    if esperar_alguno(hoja, pedido, hoja.get_by_text("Datos del Contribuyente").first) is None or not hoja.locator("#Jurisdicciones").count():
        raise FalloBot("SIFERE Web no mostró los datos del padrón.")
    pedido.padron = leer_padron(hoja.evaluate(_FILAS_PADRON))
    abrir = hoja.locator("#mostrarJurisdicciones")
    if pedido.visible and abrir.is_visible():
        # Para quien está mirando: la tabla viene cerrada.
        abrir.click()
        hoja.wait_for_timeout(3000)


def _sircar(hoja: Page, pedido: Pedido) -> None:
    """Retenciones y percepciones de las demás provincias (903 a 923), de a una. Solo consulta."""
    desde, hasta = f"{pedido.periodo}-01", f"{pedido.periodo}-31"
    vigentes = {c for c, (alta, cese) in pedido.padron.items() if alta and alta <= hasta and not (cese and cese < desde)}
    codigos = sorted(c for c in vigentes | set(pedido.jurisdicciones) if 903 <= c <= 923)
    for clase, metodo, que in (("sircar_per", "percepcion", "percepciones"), ("sircar_ret", "retencion", "retenciones")):
        hubo = False
        for codigo in codigos:
            pedido.paso(f"SIRCAR: consultando {que} de la jurisdicción {codigo}")
            hoja.goto(urljoin(hoja.url, f"srcRetencion.do?method={metodo}In"), timeout=60000)
            _seguir(hoja, pedido)
            if esperar_alguno(hoja, pedido, hoja.locator("select[name=juris]")) is None:
                raise FalloBot("SIFERE Web no mostró la consulta de SIRCAR. Puede estar lento: probá de nuevo.")
            hoja.select_option("select[name=juris]", str(codigo))
            for lado in ("Desde", "Hasta"):
                hoja.select_option(f"select[name=mes{lado}]", pedido.mes)
                hoja.select_option(f"select[name=anio{lado}]", pedido.anio)
            hoja.click('input[type="submit"][value="Buscar"]')
            _seguir(hoja, pedido)
            nada = hoja.get_by_text(re.compile(r"no se encontr", re.I)).first
            planilla = hoja.locator('a[href*="printXls"]').first
            # Se mira primero si no hay nada: el botón de Excel está en los dos casos.
            if esperar_alguno(hoja, pedido, nada, planilla) is None:
                raise FalloBot(f"SIRCAR no terminó de mostrar las {que} de la jurisdicción {codigo}. Probá de nuevo.")
            if nada.count():
                continue
            hubo = True
            with hoja.expect_download(timeout=60000) as descarga:
                planilla.click()
            nombre, datos = contenido(descarga.value)
            pedido.bajado(f"SIRCAR {que} {codigo} - {nombre}", datos, f"SIRCAR, {que} de {codigo}")
        if codigos and not hubo:
            pedido.sin_datos.add(clase)


def _sifere_web(page: Page, pedido: Pedido, solo_saldos: bool = False, solo_padron: bool = False) -> None:
    pedido.paso("Abriendo SIFERE Web")
    for intento in (1, 2, 3):
        hoja = _servicio(page, "Sifere web - consultas")
        menu = hoja.locator('a:has-text("DEDUCCIONES")').first
        cual = esperar_alguno(hoja, pedido, hoja.locator("select#selectedCuit"), menu, segundos=90)
        if not caida(hoja):
            break
        pedido.avisar("Camino: " + " > ".join(pedido.recorrido[-5:]))
        if intento == 3:
            raise FalloBot("El sitio de SIFERE (app1.comarb.gob.ar, de la Comisión Arbitral) no contesta: se probó 3 veces. "
                           "Es del sitio, no del usuario ni de la clave. Reintentá más tarde.")
        # Se abre de nuevo desde ARCA: el pase de ingreso sirve una sola vez.
        pedido.paso("El sitio de SIFERE no contestó: se abre de nuevo")
        hoja.close()
        page.bring_to_front()
    if cual == 0:
        elegir_cuit(hoja, "select#selectedCuit", pedido.cuit, "SIFERE Web")
        hoja.wait_for_timeout(500)
        hoja.click('input[type="submit"][value="Seleccionar"]')
        cual = esperar_alguno(hoja, pedido, menu)
    if cual is None:
        raise FalloBot("SIFERE Web no terminó de abrir: no apareció el menú «Deducciones». Puede estar lento o pedir algo en pantalla.")
    if solo_padron:
        return _padron(hoja, pedido)
    pedido.intentar("Saldos a favor del mes anterior", hoja, lambda: _saldos(hoja, pedido))
    if solo_saldos:
        return
    pdf = 'a[onclick*="printPdf"], img[title*="pdf" i], a:has-text("Generar PDF"), a:has-text("PDF")'
    # SIRTAC solo si el cliente lo tiene. En «Ver Retenciones» está la distribución por jurisdicción;
    # Utilitarios ofrece solo el PDF, que trae esa misma tabla.
    sitios = [("SIRCREB", "srbPadron.do?method=buscarIn")] + ([("SIRTAC", "srtPadron.do?method=buscarIn")] if pedido.sirtac else [])
    for ente, href in sitios:
        pedido.intentar(ente, hoja, lambda e=ente, h=href: _sifere(hoja, pedido, e, h, pdf))
    pedido.intentar("Padrón Web", hoja, lambda: _padron(hoja, pedido))
    pedido.intentar("SIRCAR", hoja, lambda: _sircar(hoja, pedido))


def bajar(pedido: Pedido) -> None:
    with navegador(pedido) as page:
        _entrar(page, pedido)
        # Cada servicio por separado: si SIFERE no abre, lo de Mis Retenciones no se pierde.
        pedido.intentar("Mis Retenciones", page, lambda: _mis_retenciones(page, pedido))
        page.bring_to_front()
        pedido.intentar("SIFERE Web", page, lambda: _sifere_web(page, pedido))


def bajar_saldos(pedido: Pedido) -> None:
    """Solo los saldos a favor del mes anterior, sin bajar nada más."""
    with navegador(pedido) as page:
        _entrar(page, pedido)
        _sifere_web(page, pedido, solo_saldos=True)


def bajar_padron(pedido: Pedido) -> None:
    """Solo en qué jurisdicciones está dado de alta. No baja ni cambia nada."""
    with navegador(pedido) as page:
        _entrar(page, pedido)
        _sifere_web(page, pedido, solo_padron=True)
