"""Xubio: Libros IVA Ventas y Compras, y el informe de retenciones y percepciones.

El ingreso y el cambio de empresa siguen los de ModuloNuevo, que ya pasaron por
los cambios de menú de Xubio.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from urllib.parse import urljoin

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as Demora

from .comun import ESPERA_PERSONA_MS, Cancelado, FalloBot, Pedido, contenido, ir, mostrar_ventana, navegador

INGRESO = (
    "https://connect.visma.com/?returnUrl=%2Fconnect%2Fauthorize%2Fcallback%3Fredirect_uri%3Dhttps%253A%252F%252Fxubio.com"
    "%252FNXV%252FvismaConnect%252Fcallback%26response_type%3Dcode%2520id_token%26scope%3Dopenid%2520email%26response_mode"
    "%3Dform_post%26client_id%3Dxubio%26state%3Dxubio%26nonce%3D6890436f8d7e8befea5fd4302e574b5d"
)


def _normalizar(nombre: str) -> str:
    plano = "".join(c for c in unicodedata.normalize("NFKD", nombre or "") if not unicodedata.combining(c))
    plano = re.sub(r"[^a-z0-9]+", " ", plano.lower())
    return re.sub(r"\s+", " ", re.sub(r"\b(s a s|s a|sas|sa|s r l|srl|ltda)\b", " ", plano)).strip()


def parecido(a: str, b: str) -> float:
    a, b = _normalizar(a), _normalizar(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


# Las novedades de Xubio (las muestra Poptin) tapan toda la pantalla, unos segundos después de cargar.
_CRUZ_NOVEDADES = ".poptin-popup .poptin-form-close-button:visible"
# Cada cartel trae otra cruz y puede haber dos juntos: se esconden todos desde que carga la página.
_SIN_CARTELES = """(() => { const s = new CSSStyleSheet();
  s.replaceSync('.poptin-popup, .poptin-popup-background { display: none !important; }');
  document.adoptedStyleSheets = [...document.adoptedStyleSheets, s]; })()"""


def _cerrar_novedades(cruz: Locator) -> None:
    """Toca la cruz desde la página, sin mover el mouse. Si no responde, esconde el cartel: es solo un aviso."""
    try:
        cruz.evaluate("n => n.click()", timeout=1000)
        cruz.page.wait_for_timeout(500)
        if cruz.count():
            cruz.evaluate("n => n.closest('.poptin-popup').style.setProperty('display', 'none', 'important')", timeout=1000)
    except Exception:  # noqa: BLE001 - ya no está
        pass


def _cerrar_cartel(page: Page) -> None:
    novedades = page.locator(_CRUZ_NOVEDADES).first
    if novedades.count():
        _cerrar_novedades(novedades)
    try:
        cruz = page.locator('span:text-is("x")').first
        if cruz.is_visible():
            cruz.click(timeout=1000)
    except Exception:
        pass


def _entrar(page: Page, pedido: Pedido) -> None:
    pedido.paso("Entrando")
    page.add_init_script(_SIN_CARTELES)
    # Aparece cuando quiere: Playwright lo cierra en el momento en que estorba, en cualquier paso.
    page.add_locator_handler(page.locator(_CRUZ_NOVEDADES).first, _cerrar_novedades, no_wait_after=True)
    ir(page, pedido, INGRESO)
    cookies = page.locator("#onetrust-reject-all-handler, #onetrust-accept-btn-handler").first
    page.locator("#Username").or_(cookies).first.wait_for()
    if cookies.is_visible():
        cookies.click()
    page.fill("#Username", pedido.usuario)
    page.click(".form-login-button-email")
    page.wait_for_selector("#Password", state="visible")
    page.fill("#Password", pedido.clave)
    page.click(".form-login-button-password")
    adentro = page.locator("#resaltarCompania").first
    continuar = page.locator('button:has-text("Continuar inicio")')
    try:
        adentro.or_(continuar).first.wait_for(timeout=60000)
    except Exception:
        pedido.paso("Pide algo más: resolvelo en la ventana de Chrome y el bot sigue solo")
        mostrar_ventana(page, pedido)
        adentro.or_(continuar).first.wait_for(timeout=ESPERA_PERSONA_MS)
    if continuar.is_visible():
        continuar.click()
    adentro.wait_for(timeout=60000)
    _cerrar_cartel(page)


def nombre_activo(texto: str) -> str:
    """El nombre de la empresa del encabezado. La del propio estudio viene con un rótulo arriba: «Estudio:\nNOMBRE»."""
    lineas = [x.strip() for x in texto.splitlines() if x.strip()]
    return re.sub(r"^\s*Estudio\s*:\s*", "", lineas[-1] if lineas else "", flags=re.I)


def _elegir_empresa(page: Page, pedido: Pedido) -> None:
    """Se para en la empresa del cliente. Si no puede confirmarlo, frena: bajar los
    libros de otra empresa sería peor que no bajar nada."""
    def activa() -> str:
        try:
            texto = page.locator("#resaltarCompania").first.inner_text(timeout=1000).strip()
        except Exception:
            return ""
        return nombre_activo(texto)

    if parecido(activa(), pedido.cliente) >= 0.95:
        return
    pedido.paso(f"Cambiando a la empresa {pedido.cliente}")
    # La lista completa está en la página aunque el menú esté cerrado.
    opciones = page.locator("#compania-lista li.licomp a").evaluate_all(
        "els => els.map(e => [(e.textContent || '').trim(), e.getAttribute('href') || ''])")
    candidatas = sorted(((parecido(t, pedido.cliente), t, h) for t, h in opciones if t and h), reverse=True)
    if not candidatas or candidatas[0][0] < 0.86:
        cerca = f" La más parecida es «{candidatas[0][1]}»." if candidatas else ""
        raise FalloBot(f"Xubio no tiene una empresa que se llame «{pedido.cliente}».{cerca} "
                       "El nombre del cliente tiene que ser el de Xubio.")
    _, nombre, href = candidatas[0]
    page.goto(urljoin(page.url, href), timeout=60000)
    for _ in range(120):
        if parecido(activa(), nombre) >= 0.95:
            _cerrar_cartel(page)
            return
        page.wait_for_timeout(250)
    raise FalloBot(f"Xubio no cambió a la empresa «{nombre}».")


def _menu(page: Page, href: str) -> None:
    for ultimo in (False, False, True):
        _cerrar_cartel(page)
        page.locator("a", has_text="Impuestos").first.hover()
        page.wait_for_timeout(1000)
        try:
            page.click(f'a[href="{href}"]', timeout=30000 if ultimo else 5000)
            break
        except Demora:
            # Si justo salió un cartel, al cerrarlo el mouse se fue del menú y se plegó: se abre de nuevo.
            if ultimo:
                raise
    page.mouse.move(0, 0)


def _esperar_pantalla(page: Page, pedido: Pedido, pantalla, que: str) -> None:
    """Espera que abra; si Xubio dice «Acceso denegado», frena enseguida con ese motivo."""
    for _ in range(60):
        pedido.seguir()
        if "acceso-denegado" in page.url:
            raise FalloBot(f"Xubio no deja ver {que} de «{pedido.cliente}»: dice «Acceso denegado», "
                           "el usuario de Xubio no tiene permiso en esa empresa. Pedí el permiso en Xubio o cargá el archivo a mano.")
        if pantalla.count():
            return
        page.wait_for_timeout(500)
    raise FalloBot(f"Xubio no abrió {que} en 30 segundos.")


# Toca la primera opción del filtro que no está como tiene que estar: marcada solo «default».
_TOCAR_OPCION = """opciones => {
    for (const o of opciones) {
        if (!o.getClientRects().length) continue;  // Xubio deja copias escondidas de lo elegido.
        const texto = o.innerText.trim();
        if (!texto || texto.includes("Buscar") || texto.includes("Seleccionar todos")) continue;
        if ((texto === "default") !== (o.getAttribute("aria-selected") === "true")) { o.click(); return true; }
    }
    return false;
}"""


def _libro(page: Page, pedido: Pedido, libro: str) -> None:
    pedido.paso(f"Abriendo el Libro IVA {libro}")
    _menu(page, f"/NXV/impuestos/libro-iva-{libro.lower()}")
    contenedor = f"#libro-iva-{libro.lower()} iframe"
    _esperar_pantalla(page, pedido, page.locator(contenedor).first, f"el Libro IVA {libro}")
    marco = page.frame_locator(contenedor)
    for campo, valor in (("fechaDesdeControl", pedido.desde), ("fechaHastaControl", pedido.hasta)):
        marco.locator(f"input[formcontrolname='{campo}']").fill(valor)
        page.wait_for_timeout(300)
    try:
        # Solo la opción «default» del filtro, como en el bot original.
        marco.locator("mat-select[formcontrolname='selectorControl']").click(timeout=5000)
        opciones = marco.locator("mat-option")
        opciones.first.wait_for(timeout=5000)
        page.wait_for_timeout(800)
        # De a una y mirando la lista de nuevo: con varios circuitos, Xubio la rearma en cada toque.
        for _ in range(20):
            if not opciones.evaluate_all(_TOCAR_OPCION):
                break
            page.wait_for_timeout(300)
        else:
            raise FalloBot("El filtro no quedó en «default».")
    except Cancelado:
        raise
    except Exception:
        pedido.paso(f"Libro {libro}: no se pudo ajustar el filtro «default», revisá el resultado")
    # Abierta, la lista tapa el botón «Aplicar».
    fondo = marco.locator(".cdk-overlay-backdrop")
    for _ in range(5):
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        if not fondo.count():
            break
        fondo.last.evaluate("n => n.click()")
        page.wait_for_timeout(400)
    try:
        marco.locator("mat-checkbox input[type='checkbox']").first.uncheck(force=True, timeout=2000)
    except Exception:
        pass
    marco.locator("button:has-text('Aplicar')").click()

    exportar = marco.locator('[id="exportar aut_exportar"]')
    vacio = marco.locator('text="No hay registros para mostrar"')
    for _ in range(180):
        pedido.seguir()
        if exportar.is_enabled():
            with page.expect_download(timeout=60000) as descarga:
                exportar.click()
            nombre, datos = contenido(descarga.value)
            return pedido.bajado(f"Xubio - IVA {libro} - {nombre}", datos, f"Libro IVA {libro}")
        if vacio.is_visible():
            pedido.paso(f"No hay {libro} en el mes")
            pedido.sin_datos.add(libro.lower())
            return
        page.wait_for_timeout(1000)
    raise FalloBot(f"Xubio tardó más de 3 minutos en armar el Libro IVA {libro}.")


def _retenciones_y_percepciones(page: Page, pedido: Pedido) -> None:
    pedido.paso("Abriendo Retenciones y Percepciones")
    nombre, datos = _informe(page, pedido, "/NXV/impuestos/retenciones-y-percepciones", "Retenciones y Percepciones")
    pedido.bajado(f"Xubio - {nombre}", datos, "informe de retenciones y percepciones")


def _ventas_por_provincia(page: Page, pedido: Pedido) -> None:
    """A qué provincia va cada venta: de ahí sale la base de una jurisdicción nueva."""
    if "ventas" in pedido.sin_datos:
        pedido.sin_datos.add("ventas_provincia")
        return
    pedido.paso("Abriendo Ventas por Provincia")
    nombre, datos = _informe(page, pedido, "/NXV/impuestos/ventas-por-provincia", "Ventas por Provincia")
    pedido.bajado(f"Xubio - Ventas por Provincia - {nombre}", datos, "Ventas por Provincia")


def leer_posicion(respuesta: str) -> tuple[float, float]:
    """(saldo técnico, libre disponibilidad) del mes anterior. Lo que está a favor viene en negativo.

    Cada renglón es «categoría,saldo,cuenta,orden,CÓDIGO», separados por punto y coma."""
    datos = re.search(r"<data><!\[CDATA\[(.*?)\]\]></data>", respuesta, re.S)
    saldos = {}
    for renglon in datos[1].split(";") if datos else []:
        partes = renglon.strip().rsplit(",", 4)
        if len(partes) == 5 and re.fullmatch(r"-?\d+(\.\d+)?", partes[1]):
            saldos[partes[4]] = float(partes[1])
    codigos = ("IVA_SALDO_PERIODO_ANTERIOR", "IVA_SALDO_FAVOR_DISPONIBILIDAD_PERIODO")
    if not all(c in saldos for c in codigos):
        raise FalloBot("El informe Posición IVA no trajo los saldos del mes anterior: escribilos a mano en la proyección.")
    tecnico, libre = (round(max(-saldos[c], 0.0), 2) for c in codigos)
    return tecnico, libre


def _posicion_iva(page: Page, pedido: Pedido) -> None:
    """Solo lee los saldos a favor con que empieza el mes."""
    pedido.paso("Abriendo Posición IVA")
    _menu(page, "/NXV/impuestos/posicion-iva")
    filtro = page.locator("#FAFWebReportFilterPopupDiv")
    _esperar_pantalla(page, pedido, filtro, "la Posición IVA")
    filtro.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(1000)
    mes = str(int(pedido.mes))
    page.locator("div[name='wdg_p_Mes'] select").select_option(mes)
    page.locator("div[name='wdg_p_Anio'] input").first.evaluate(
        """(n, v) => { n.value = v; n.dispatchEvent(new Event('input', {bubbles: true}));
                       n.dispatchEvent(new Event('change', {bubbles: true})); }""", pedido.anio)
    page.wait_for_timeout(300)
    with page.expect_response(lambda r: "/webreport/data" in r.url, timeout=60000) as respuesta:
        page.locator("a.btnFilterAcep").click(force=True)
    # Los saldos de otro mes serían peores que ninguno: se mira qué se pidió de verdad.
    pedido_a_xubio = respuesta.value.request.post_data or ""
    if not all(re.search(rf'name="{campo}" value="{valor}"', pedido_a_xubio) for campo, valor in (("p_Mes", mes), ("p_Anio", pedido.anio))):
        raise FalloBot("Xubio no tomó el mes en la Posición IVA: escribí los saldos a mano en la proyección.")
    pedido.saldos_iva = leer_posicion(respuesta.value.text())
    pedido.avisar("Leído: saldos de IVA del mes anterior")


def _informe(page: Page, pedido: Pedido, href: str, que: str) -> tuple[str, bytes]:
    """Los informes que piden las fechas en un cartel y se exportan desde «Acciones»."""
    _menu(page, href)
    _esperar_pantalla(page, pedido, page.locator("#FAFWebReportFilterPopupDiv"), que)
    page.locator("#FAFWebReportFilterPopupDiv").wait_for(state="visible", timeout=30000)
    for lado, valor in (("wdg_p_FechaDesde", pedido.desde), ("wdg_p_FechaHasta", pedido.hasta)):
        dia, mes, anio = valor.split("/")
        for campo, parte in (("month", mes), ("year", anio), ("day", dia)):
            # Se escribe directo: si se tipea, Xubio salta solo de casillero y desordena la fecha.
            page.locator(f"div[name='{lado}'] input[name='{campo}']").evaluate(
                """(n, v) => { n.value = v; n.dispatchEvent(new Event('input', {bubbles: true}));
                               n.dispatchEvent(new Event('change', {bubbles: true})); }""", parte)
            page.wait_for_timeout(200)
    page.locator("a.btnFilterAcep").click(force=True)
    page.wait_for_timeout(4000)
    acciones = page.locator('a.agrupador:has-text("Acciones")').first
    acciones.wait_for(timeout=30000)
    acciones.click(force=True)
    page.wait_for_timeout(1000)
    exportar = page.locator('a.submenu[botonid="Exportar"], a.submenu:has-text("Exportar")').first
    exportar.hover()
    page.wait_for_timeout(500)
    exportar.click(force=True)
    page.wait_for_timeout(1000)
    with page.expect_download(timeout=60000) as descarga:
        page.locator('li:has-text("Exportar a Excel")').first.click(force=True)
    return contenido(descarga.value)


def bajar(pedido: Pedido) -> None:
    with navegador(pedido) as page:
        _entrar(page, pedido)
        _elegir_empresa(page, pedido)
        pedido.intentar("Libro IVA Ventas", page, lambda: _libro(page, pedido, "Ventas"))
        if pedido.por_provincia:
            pedido.intentar("Ventas por Provincia", page, lambda: _ventas_por_provincia(page, pedido))
        pedido.intentar("Libro IVA Compras", page, lambda: _libro(page, pedido, "Compras"))
        pedido.intentar("Retenciones y Percepciones", page, lambda: _retenciones_y_percepciones(page, pedido))
        if pedido.iva:
            pedido.intentar("Posición IVA", page, lambda: _posicion_iva(page, pedido))
