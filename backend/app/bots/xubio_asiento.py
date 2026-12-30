"""Xubio: carga el asiento de provisión de IIBB del mes (Contabilidad, Asientos Manuales).

Es el mismo asiento que se hacía a mano: al Debe una cuenta de gasto y al Haber una de pasivo, por el
anticipo del mes, con fecha del último día y concepto «Asiento de Provisión de IIBB MM-AAAA». Las
cuentas cambian según el cliente: se eligen en la página entre las del plan de cuentas de su empresa en
Xubio (se recomiendan «Ingresos Brutos» y «Provisión Ingresos Brutos»). Antes de cargar se fija que no
esté: si el del mes ya está, frena y avisa, porque cargarlo dos veces duplicaría el gasto. Con
`guardar=False` es una prueba: llena todo, saca la foto y no guarda.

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
_SELECTOR = "/NXV/selector"


def leer_cuentas(respuesta: str) -> list[dict]:
    """La lista del buscador de cuentas de Xubio: «id,nombre,código;…» (el nombre puede tener comas)."""
    datos = re.search(r"<!\[CDATA\[(.*?)\]\]>", respuesta, re.S)
    cuentas = []
    for item in (datos[1] if datos else "").split(";"):
        partes = item.split(",")
        if len(partes) >= 3 and re.fullmatch(r"[\d.]+", partes[-1].strip()):
            cuentas.append({"nombre": ",".join(partes[1:-1]).strip(), "codigo": partes[-1].strip()})
    return sorted(cuentas, key=lambda c: [int(x) for x in c["codigo"].split(".") if x.isdigit()])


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


def _cuenta(page: Page, fila: int, cuenta: dict) -> None:
    """Elige la cuenta exacta del desplegable (nombre y código). Nunca «Crear Cuenta»."""
    nombre, codigo = cuenta["nombre"], cuenta.get("codigo", "")
    _celda(page, "CuentaID", fila, nombre)
    exacto = lambda texto: page.locator("td").filter(has_text=re.compile(rf"^\s*{re.escape(texto)}\s*$"))  # noqa: E731
    opcion = exacto(nombre).locator("visible=true").first
    if codigo:
        fila_ok = page.locator("tr").filter(has=exacto(nombre)).filter(has=exacto(codigo)).locator("visible=true").first
        if fila_ok.count():
            opcion = fila_ok.locator("td").first
    try:
        opcion.wait_for(timeout=15000)
    except Exception as e:
        raise FalloBot(f"Xubio no tiene la cuenta «{nombre}» en esta empresa: elegí otra en el paso 4 o creala en Xubio.") from e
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


def _cuentas(page: Page, pedido: Pedido) -> list[dict]:
    """El plan de cuentas de la empresa, del buscador de cuentas del asiento nuevo. Solo mira: no llena nada."""
    pedido.paso(f"{pedido.cliente}: trayendo las cuentas de Xubio")
    ir(page, pedido, NUEVO)
    celda = page.locator("td#AsientoItems_CuentaID_1")
    xubio._esperar_pantalla(page, pedido, celda, "el asiento nuevo")
    celda.wait_for(timeout=30000)
    page.wait_for_timeout(1500)
    rechazar = page.locator("#onetrust-reject-all-handler")
    if rechazar.is_visible():
        rechazar.click()
    # Con «.» el buscador trae todas las cuentas que se pueden usar (todas tienen código con puntos).
    with page.expect_response(lambda r: _SELECTOR in r.url, timeout=30000) as respuesta:
        _celda(page, "CuentaID", 1, ".")
    cuentas = leer_cuentas(respuesta.value.text())
    page.keyboard.press("Escape")
    if not cuentas:
        raise FalloBot("Xubio no devolvió el plan de cuentas de la empresa.")
    return cuentas


def _llenar(page: Page, pedido: Pedido, importe: float, debe: dict, haber: dict) -> None:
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
    _cuenta(page, 1, debe)
    _celda(page, "M_ImporteMonTransaccionDebe", 1, _importe(importe))
    _celda(page, "Descripcion", 1, texto)
    page.locator("input.addItem").first.click()
    page.wait_for_timeout(1000)
    _cuenta(page, 2, haber)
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

    Cada bloque trae sus cuentas en «debe» y «haber» ({nombre, codigo}). Si el asiento del mes ya está, frena
    con ese cliente y avisa. `al_terminar(id, estado, detalle, ya, foto)` se llama con cada uno, salga bien o mal.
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
                    mes = f"{pedido.periodo[5:]}/{pedido.periodo[:4]}"
                    al_terminar(b["id"], "ya", f"Ya se creó el asiento de provisión de {mes} en Xubio ({ya}): no se creó otro.", ya, None)
                    continue
                _llenar(page, pedido, b["anticipo"], b.get("debe") or {"nombre": DEBE}, b.get("haber") or {"nombre": HABER})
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


def bajar_cuentas(pedido: Pedido, clientes: list[dict], al_terminar) -> None:
    """Entra una vez y trae el plan de cuentas de la empresa de cada cliente. Solo consulta.

    `al_terminar(id, cuentas, error)`.
    """
    with navegador(pedido) as page:
        page.on("dialog", lambda d: d.accept())  # «¿salir sin guardar?» del asiento que no se llenó: sí
        xubio._entrar(page, pedido)
        for c in clientes:
            pedido.seguir()
            pedido.cliente, pedido.cuit = c["nombre"], c["cuit"]
            try:
                xubio._elegir_empresa(page, pedido)
                al_terminar(c["id"], _cuentas(page, pedido), "")
            except Exception as e:
                if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                    raise
                al_terminar(c["id"], [], explicar(e, pedido.ultimo_paso))


def bajar_ventas(pedido: Pedido, clientes: list[dict], al_terminar, al_traer_cuentas=None) -> None:
    """Entra una vez y baja el Libro IVA Ventas del mes de cada cliente. Solo consulta.

    `al_terminar(id, nombre, datos | None, error, provincias, motivo)`: sin datos y sin error es que no hubo ventas.
    También baja Ventas por Provincia: dice si vendió donde no está dado de alta.
    Con `al_traer_cuentas(id, cuentas)`, de paso trae el plan de cuentas de la empresa, para el asiento.
    """
    with navegador(pedido) as page:
        page.on("dialog", lambda d: d.accept())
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
                    provincias, motivo = None, ""
                    try:
                        xubio._ventas_por_provincia(page, pedido)
                        provincias = pedido.bajados[-1]
                    except Exception as e:  # noqa: BLE001 - las ventas quedan igual y la pantalla avisa lo que falta
                        if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                            raise
                        pedido.paso(f"{pedido.cliente}: no se pudo bajar Ventas por Provincia")
                        motivo = ("Tu usuario de Xubio no tiene permiso para ver Ventas por Provincia de esta empresa: pedilo en Xubio y bajá de nuevo las ventas."
                                  if "Acceso denegado" in str(e) else f"{explicar(e, pedido.ultimo_paso)} Bajá de nuevo las ventas de Xubio.")
                    al_terminar(c["id"], nombre, datos, "", provincias, motivo)
                else:
                    al_terminar(c["id"], "", None, "")
                if al_traer_cuentas:
                    try:
                        al_traer_cuentas(c["id"], _cuentas(page, pedido))
                    except Exception as e:  # noqa: BLE001 - sin las cuentas, las ventas igual sirven
                        if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                            raise
                        pedido.paso(f"{pedido.cliente}: no se pudieron traer las cuentas de Xubio")
            except Exception as e:
                if type(e).__name__ == "Cancelado" or ventana_cerrada(e):
                    raise
                al_terminar(c["id"], "", None, explicar(e, pedido.ultimo_paso))
