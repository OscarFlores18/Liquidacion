"""SIFERE Web - DDJJ: importa los lotes de deducciones en el borrador del mes.

Llega hasta «Carga de Deducciones» > «Importar nuevo lote». No crea declaraciones, no aprieta «Incluir
Deducciones en DJ», no finaliza ni presenta: eso queda para la persona. Si el mes no tiene borrador, avisa.
"""

from __future__ import annotations

import re

from playwright.sync_api import Frame, Page

from .arca import _entrar, _servicio
from .comun import FalloBot, Pedido, esperar_alguno, esperar_red, navegador

BASE = "https://sifereweb.comarb.gob.ar/sifereweb/"
_LISTA = "MostrarListaDDJJController.do"
_TIPOS = {"percepciones": re.compile(r"^\W*2\b.*percepci", re.I), "retenciones": re.compile(r"^\W*1\b.*retenci", re.I)}
_GRILLA = """() => jQuery('#tableMensualDj').DataTable().rows().data().toArray().map(f => {
  const x = document.createElement('div'); x.innerHTML = f.acciones;
  const editar = [...x.querySelectorAll('a')].map(a => a.getAttribute('href') || '').find(h => h.includes('editarDjMensual'));
  return [f.anticipo, f.estado, editar || ''];
})"""


class SesionAbierta(FalloBot):
    """Ya hay una sesión abierta con ese CUIT: hay que preguntar antes de cortarla."""


def borrador(filas: list[list[str]], periodo: str) -> str:
    """El número de la DDJJ del mes que está en borrador. Si no hay una sola, lo explica."""
    mes = periodo.replace("-", "")
    del_mes = [f for f in filas if re.match(rf"\s*{mes}\s*-", f[0])]
    numeros = [m[1] for f in del_mes if "BORRADOR" in f[1].upper() and (m := re.search(r"editarDjMensual\(.*?,\s*(\d+)\s*\)", f[2]))]
    if len(numeros) == 1:
        return numeros[0]
    if numeros:
        raise FalloBot("Hay más de un borrador de ese mes en SIFERE: dejá solo el que corresponde y probá de nuevo.")
    if any("PRESENTADA" in f[1].upper() for f in del_mes):
        raise FalloBot("La DDJJ de ese mes ya está presentada en SIFERE. Si hay que cambiarla, creá la rectificativa y probá de nuevo.")
    raise FalloBot("No hay un borrador de ese mes en SIFERE: creá la DDJJ y probá de nuevo.")


def _elegir_cliente(hoja: Page, pedido: Pedido, cortar: bool) -> None:
    hoja.locator("select#cuit").wait_for(timeout=60000)
    valores = hoja.locator("select#cuit").evaluate("s => [...s.options].map(o => o.value)")
    valor = next((v for v in valores if pedido.cuit in re.sub(r"\D", "", v)), None)
    if not valor:
        raise FalloBot(f"El usuario de ARCA no tiene al CUIT {pedido.cuit} en SIFERE Web - DDJJ.")
    hoja.select_option("select#cuit", valor)
    hoja.locator("input[value='Seleccionar']").click()
    confirmar = hoja.locator("input[value*='Confirmar Ingreso']")
    menu = hoja.locator(f"a[href='{_LISTA}']").first
    confirmar.or_(menu).first.wait_for(state="attached", timeout=60000)
    if confirmar.count():
        if not cortar:
            raise SesionAbierta("Hay una sesión de este CUIT abierta en SIFERE. No se cortó ni se importó nada.")
        pedido.paso("Cortando la sesión que estaba abierta")
        confirmar.click()
        menu.wait_for(state="attached", timeout=60000)


def _salir(hoja: Page) -> None:
    """Sale con «Salir», para no dejar la sesión tomada."""
    try:
        salir = hoja.locator("a[href='SalirSistemaController.do']").first
        if salir.count():
            salir.evaluate("a => a.click()")
            hoja.wait_for_timeout(2000)
    except Exception:  # noqa: BLE001 - ya se está saliendo
        pass


def _marco(hoja: Page, pedido: Pedido, parte: str) -> Frame:
    """El marco de adentro de la página que tiene esa dirección, cuando termina de cargar."""
    for _ in range(60):
        pedido.seguir()
        for f in hoja.frames:
            if parte in f.url and f.locator("form").count():
                return f
        hoja.wait_for_timeout(500)
    raise FalloBot("SIFERE no terminó de mostrar la pantalla de deducciones: puede estar lento. Probá de nuevo.")


def _boton(ui: Frame, id_: str):
    return ui.locator(f"[id='deduccionesExportForm:{id_}']")


def _cerrar_cuadro(hoja: Page, pedido: Pedido, cuadro: Frame, texto: str) -> None:
    cuadro.locator("button").filter(has_text=re.compile(rf"^\s*{texto}\s*$", re.I)).first.click()
    for _ in range(20):
        if cuadro.is_detached():
            return
        hoja.wait_for_timeout(500)
    raise FalloBot("SIFERE no cerró un cuadro de la pantalla de deducciones. Revisá cómo quedó antes de repetir.")


def _importados(hoja: Page, pedido: Pedido, ui: Frame) -> list[dict]:
    """Los lotes que ya tiene el borrador, de «Consultar lotes ingresados»."""
    _boton(ui, "verLotes").click()
    cuadro = _marco(hoja, pedido, "lotesDj")
    hoja.wait_for_timeout(1000)
    filas = cuadro.evaluate("""() => [...document.querySelectorAll("[id='lotesForm:lotesDetalle_data'] tr")]
      .map(tr => [...tr.querySelectorAll('td')].map(td => td.innerText.trim())).filter(f => f.length >= 7)""")
    _cerrar_cuadro(hoja, pedido, cuadro, "Cerrar")
    return [{"tipo": f[1], "archivo": f[3], "registros": f[4], "correctos": f[5], "erroneos": f[6]} for f in filas]


def _llenar(hoja: Page, pedido: Pedido, ui: Frame, lote: str, nombre: str, datos: bytes) -> Frame:
    """El cuadro «Importar nuevo lote» completo, sin apretar «Importar»: hasta ahí no se manda nada."""
    _boton(ui, "boton_ingreso_por_lote_deduccion").click()
    cuadro = _marco(hoja, pedido, "importFile")
    tipo = cuadro.locator("select[id='importFileForm:TipoDeduccion_input']")
    opciones = tipo.evaluate("s => [...s.options].map(o => [o.value, o.text])")
    valor = next((v for v, texto in opciones if _TIPOS[lote].search(texto)), None)
    if not valor:
        raise FalloBot(f"SIFERE no ofrece el tipo de deducción para {lote}: pudo haber cambiado la pantalla.")
    tipo.select_option(valor, force=True)
    archivo = cuadro.locator("input[id='importFileForm:chooseLote_input']:not([disabled])")
    archivo.wait_for(state="attached", timeout=20000)  # Se habilita recién al elegir el tipo.
    jurisdiccion = cuadro.locator("select[id='importFileForm:TipoJurisdiccion_input']")
    todas = next((v for v in jurisdiccion.evaluate("s => [...s.options].map(o => o.value)") if v.startswith("999")), None)
    if not todas:
        raise FalloBot("SIFERE no ofrece «999-Múltiples jurisdicciones»: pudo haber cambiado la pantalla.")
    jurisdiccion.select_option(todas, force=True)
    archivo.set_input_files({"name": nombre, "mimeType": "text/plain", "buffer": datos})
    hoja.wait_for_timeout(1500)
    if not tipo.evaluate("(s, v) => s.value === v", valor) or not jurisdiccion.evaluate("(s, v) => s.value === v", todas):
        raise FalloBot("SIFERE cambió lo elegido en el cuadro de importación: no se importó.")
    return cuadro


def _avisos(hoja: Page) -> str:
    """Los mensajes de SIFERE a la vista, en cualquiera de los marcos."""
    textos: list[str] = []
    for f in hoja.frames:
        try:
            textos += f.evaluate("""() => [...document.querySelectorAll('.ui-growl-item, .ui-messages, .ui-message, .swal2-popup')]
              .filter(e => e.getClientRects().length).map(e => e.innerText.replace(/\\s+/g, ' ').trim()).filter(Boolean)""")
        except Exception:  # noqa: BLE001 - el marco se cerró justo
            continue
    return " · ".join(dict.fromkeys(textos))[:300]


def _numero(texto: str) -> int:
    return int(re.sub(r"\D", "", texto) or 0)


def resultado(texto: str) -> tuple[int, int] | None:
    """(insertados, con error) del cuadro «Resultados de la importación del lote»."""
    bien = re.search(r"Cantidad insertados:\s*(\d+)", texto)
    mal = re.search(r"con error NO insertados:\s*(\d+)", texto)
    return (int(bien[1]), int(mal[1])) if bien and mal else None


def _cuadro(hoja: Page, parte: str) -> Frame | None:
    return next((f for f in hoja.frames if parte in f.url), None)


def _importar(hoja: Page, pedido: Pedido, ui: Frame, cuadro: Frame, lote: str, nombre: str, cantidad: int) -> str:
    pedido.paso(f"Importando {lote}")
    cuadro.locator("button").filter(has_text=re.compile(r"^\s*Importar\s*$")).first.click()
    mensaje, dicho = "", None
    for _ in range(120):  # Sin mirar «Cancelar»: ya se mandó y hay que saber cómo quedó.
        hoja.wait_for_timeout(500)
        final = _cuadro(hoja, "resultadoLote")
        if final and (dicho := resultado(final.locator("body").inner_text())):
            break
        mensaje = _avisos(hoja) or mensaje
        if mensaje and not final:
            break
    pedido.fotografiar(hoja)
    if final := _cuadro(hoja, "resultadoLote"):
        _cerrar_cuadro(hoja, pedido, final, "Cerrar")
        hoja.wait_for_timeout(1000)
    if _cuadro(hoja, "importFile"):
        _cerrar_cuadro(hoja, pedido, cuadro, "Salir")
    if dicho and (dicho[1] or dicho[0] != cantidad):
        raise FalloBot(f"SIFERE cargó {dicho[0]} de {cantidad} {lote} y rechazó {dicho[1]}. Revisalas en SIFERE, en «Consultar lotes ingresados», antes de repetir.")
    # Lo que vale es lo que quedó en el borrador.
    puesto = next((x for x in _importados(hoja, pedido, ui) if x["archivo"] == nombre), None)
    if not puesto:
        raise FalloBot(f"SIFERE no muestra el lote de {lote} después de importarlo" + (f": «{mensaje}»." if mensaje else ".") + " Revisalo en SIFERE antes de repetir.")
    if _numero(puesto["erroneos"]) or _numero(puesto["correctos"]) != cantidad:
        raise FalloBot(f"El lote de {lote} quedó con {puesto['correctos']} renglones correctos de {cantidad} y {puesto['erroneos']} con error. "
                       "Revisalo en SIFERE, en «Consultar lotes ingresados».")
    return f"{cantidad} {lote}"


def llevar(pedido: Pedido, lotes: list[tuple[str, str, bytes, int]], importar: bool, cortar: bool) -> str:
    """Lleva los lotes (lote, nombre, datos, renglones) al borrador del mes. Sin `importar`, los completa y sale."""
    with navegador(pedido) as page:
        _entrar(page, pedido)
        pedido.paso("Abriendo SIFERE Web - DDJJ")
        hoja = _servicio(page, "SIFERE WEB - DDJJ")
        _elegir_cliente(hoja, pedido, cortar)
        try:
            pedido.paso("Buscando el borrador del mes")
            hoja.goto(BASE + _LISTA, timeout=60000)
            hoja.wait_for_function("""() => window.jQuery && jQuery.fn.dataTable && jQuery.fn.dataTable.isDataTable('#tableMensualDj')
              && jQuery('#tableMensualDj').DataTable().rows().count() > 0""", timeout=60000)
            numero = borrador(hoja.evaluate(_GRILLA), pedido.periodo)
            hoja.goto(f"{BASE}MostrarDDJJController.do?idDDJJ={numero}", timeout=60000)
            titulo = hoja.get_by_text(re.compile(rf"{pedido.periodo.replace('-', '')}\b.*CM03", re.I)).first
            if esperar_alguno(hoja, pedido, titulo) is None:
                raise FalloBot("SIFERE abrió una declaración que no es la del mes: no se importó nada.")
            pedido.paso("Abriendo Carga de Deducciones")
            hoja.get_by_text("Carga de Deducciones", exact=True).last.click()
            ui = _marco(hoja, pedido, "deducciones-ui/module")
            esperar_red(hoja)
            ya = {x["archivo"] for x in _importados(hoja, pedido, ui)}
            repetidos = [lote for lote, nombre, _, _ in lotes if nombre in ya]
            faltan = [x for x in lotes if x[1] not in ya]
            hechos = []
            for lote, nombre, datos, cantidad in faltan:
                pedido.paso(f"Completando el lote de {lote}")
                cuadro = _llenar(hoja, pedido, ui, lote, nombre, datos)
                if importar:
                    pedido.seguir()
                    hechos.append(_importar(hoja, pedido, ui, cuadro, lote, nombre, cantidad))
                else:
                    pedido.fotografiar(hoja)
                    hoja.wait_for_timeout(5000)  # Para que se vea cómo queda.
                    _cerrar_cuadro(hoja, pedido, cuadro, "Salir")
                    hechos.append(f"{cantidad} {lote}")
        finally:
            _salir(hoja)
    aviso = f" Ya estaba importado el lote de {' y '.join(repetidos)}: no se repitió." if repetidos else ""
    if not hechos:
        return aviso.strip()
    if importar:
        return f"Importado en SIFERE: {' y '.join(hechos)}. Falta «Incluir Deducciones en DJ» y presentar, que lo hacés vos.{aviso}"
    return f"Prueba lista: se completó {' y '.join(hechos)} y no se importó nada.{aviso}"
