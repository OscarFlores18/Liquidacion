"""ARCA: el saldo de IVA a favor con que cerró el mes anterior y cuánto se le restó por deudas de meses anteriores.

- Portal IVA: la declaración jurada presentada (F. 2051), con los saldos del 1.º y del 2.º párrafo.
- Sistema de Cuentas Tributarias, Compensación: el saldo de IVA final. No se busca en qué se usó cada parte.

Solo consulta. En la pantalla de Compensaciones se lee el total y nada más: no se tilda, no se agrega ni se confirma nada.
"""

from __future__ import annotations

import re

from playwright.sync_api import Frame, Page

from ..lectores import fecha, numero
from ..periodos import mes_anterior
from .arca import _entrar, _servicio
from .comun import FalloBot, Pedido, esperar_alguno, esperar_red, navegador

_SCT = "Sistema de Cuentas Tributarias"
_CUIT_SCT = 'select[name="$PropertySelection"]'
_PARES = r"""() => [...document.querySelectorAll('.panel-totals-item')].map((e) => [...e.querySelectorAll('p')].map((p) => p.innerText.replace(/\s+/g, ' ').trim()))"""
_FILAS = r"""() => [...document.querySelectorAll('tr')].map((f) => [...f.cells].map((c) => c.innerText.replace(/\s+/g, ' ').trim()))"""


def _pesos(texto: str) -> float:
    n = numero(texto.replace("$", "").strip())
    if n is None:
        raise FalloBot("ARCA mostró un importe con un formato que no se reconoce.")
    return round(n, 2)


def leer_declaracion(pares: list[list[str]]) -> dict[str, float]:
    """Los saldos a favor del contribuyente con que cerró la declaración: técnico (1.º párrafo) y libre disponibilidad (2.º).

    Los que no hay, el formulario no los muestra: se comprueba con la cuenta antes de darlos por cero."""
    v = {p[0].lower().replace("é", "e").replace("í", "i"): _pesos(p[1]) for p in pares if len(p) == 2}

    def dato(patron: str) -> float | None:
        return next((n for rotulo, n in v.items() if re.search(patron, rotulo)), None)

    debito, credito = dato(r"^total del debito fiscal"), dato(r"^total del credito fiscal")
    if debito is None or credito is None:
        raise FalloBot("La declaración de IVA no mostró los totales de siempre: escribí los saldos a mano.")
    antes = dato(r"^saldo tecnico a favor del contribuyente del periodo anterior") or 0.0
    tecnico = dato(r"^saldo tecnico a favor del contribuyente(?!.*anterior)")
    libre = dato(r"^saldo de libre disponibilidad a favor del contribuyente")
    a_arca = max(round(debito - credito - antes, 2), 0.0)
    esperado = max(round(credito + antes - debito, 2), 0.0)
    creditos = round((dato(r"libre disponibilidad del periodo anterior") or 0.0) + (dato(r"^total de retenciones") or 0.0), 2)
    if (tecnico is None and esperado > 0.05) or (libre is None and creditos - a_arca > 0.05):
        raise FalloBot("No se encontraron los saldos a favor en la declaración de IVA: escribilos a mano.")
    return {"tecnico": tecnico or 0.0, "libre": libre or 0.0}


def saldo_disponible(pantalla: str, impuestos: list[str]) -> float | None:
    """El saldo de IVA de la lista de saldos a favor. None si la lista no suma el total de arriba: falta que cargue."""
    total = re.search(r"SALDO A FAVOR\s*\$\s*([\d.,]+)", pantalla)
    saldos = [(t.strip().split("\n")[0].strip(), re.search(r"Total:\s*\$\s*([\d.,]+)", t)) for t in impuestos]
    if not total or not all(m for _, m in saldos) or abs(sum(_pesos(m[1]) for _, m in saldos) - _pesos(total[1])) > 0.01:
        return None
    return round(sum(_pesos(m[1]) for nombre, m in saldos if nombre == "IVA"), 2)


def comparar(declaracion: dict, disponible: float) -> dict:
    """Lo declarado contra el saldo final. Si queda menos, es porque se le restó lo que debía de meses anteriores."""
    if disponible > declaracion["libre"] + 0.01:
        return {**declaracion, "disponible": None, "compensado": 0.0}
    return {**declaracion, "disponible": disponible, "compensado": max(round(declaracion["libre"] - disponible, 2), 0.0)}


def _con_guiones(cuit: str) -> str:
    return f"{cuit[:2]}-{cuit[2:10]}-{cuit[10:]}"


def _representando(hoja: Page) -> str:
    texto = hoja.evaluate("() => document.body.innerText")
    hallado = re.search(r"REPRESENTANDO A:.*?CUIT\s*([\d-]{11,13})", texto, re.S | re.I)
    return re.sub(r"\D", "", hallado[1]) if hallado else ""


def _boton(hoja: Page | Frame, texto: str):
    return hoja.locator("button").filter(has_text=re.compile(rf"^\s*{texto}\s*$", re.I))


def _portal_iva(page: Page, pedido: Pedido) -> bool:
    """Lee la declaración del mes anterior. Devuelve si es la última presentada: si no, el saldo de hoy ya no se compara con ella."""
    pedido.paso("Abriendo Portal IVA")
    hoja = _servicio(page, "Portal IVA")
    cambiar, consultar = hoja.locator('a[href="#/changeRelation"]').first, _boton(hoja, "consultar")
    if esperar_alguno(hoja, pedido, consultar.first) is None:
        raise FalloBot("Portal IVA no terminó de abrir. Puede estar lento: probá de nuevo.")
    hoja.wait_for_timeout(1500)
    if _representando(hoja) != pedido.cuit:
        pedido.paso("Eligiendo la empresa en Portal IVA")
        cambiar.click()
        empresa = hoja.locator("a.panel").filter(has_text=_con_guiones(pedido.cuit)).first
        if esperar_alguno(hoja, pedido, empresa, segundos=20) is None:
            raise FalloBot(f"El usuario de ARCA no tiene al CUIT {pedido.cuit} en Portal IVA. Revisá que tenga delegado el servicio.")
        empresa.click()
        esperar_alguno(hoja, pedido, consultar.first)
        hoja.wait_for_timeout(1500)
        if _representando(hoja) != pedido.cuit:
            raise FalloBot("Portal IVA no cambió a la empresa del cliente: no se leyó nada.")
    anterior = mes_anterior(pedido.periodo)
    mes = f"{anterior[5:]}/{anterior[:4]}"
    pedido.paso(f"Buscando la declaración de IVA de {mes}")
    consultar.first.click()
    # Primero está Libro IVA y después Declaración Jurada de IVA.
    hoja.wait_for_url(re.compile(r"#/anteriores"), timeout=30000)
    consultar.nth(1).wait_for(timeout=30000)
    consultar.nth(1).click()
    hoja.wait_for_url(re.compile(r"#/declaraciones\.anteriores"), timeout=30000)
    presentadas = hoja.locator('button[title="Descargar formulario"]')
    if esperar_alguno(hoja, pedido, presentadas.first) is None:
        raise FalloBot("Portal IVA no mostró declaraciones de IVA presentadas.")
    hoja.wait_for_timeout(1000)
    filas = [(i, f) for i, f in enumerate(hoja.evaluate(_FILAS)) if len(f) >= 5 and re.fullmatch(r"\d\d/\d{4}", f[1])]
    suyas = [(i, f) for i, f in filas if f[1] == mes]
    if not suyas:
        raise FalloBot(f"La declaración de IVA de {mes} todavía no figura presentada.")
    # Si hay rectificativas, vale la última.
    i, fila = max(suyas, key=lambda x: fecha(x[1][4]) or "")
    if fila[2] != "2051":
        raise FalloBot(f"La declaración de {mes} es un formulario {fila[2]}, que el bot no sabe leer: escribí los saldos a mano.")
    hoja.locator("tr").nth(i).locator('button[title="Descargar formulario"]').click()
    if esperar_alguno(hoja, pedido, hoja.locator(".panel-totals-item").first) is None:
        raise FalloBot(f"ARCA no terminó de mostrar la declaración de {mes}. Probá de nuevo.")
    hoja.wait_for_timeout(1500)
    texto = hoja.evaluate("() => document.body.innerText")
    if anterior.replace("-", "") not in texto or _representando(hoja) != pedido.cuit:
        raise FalloBot("ARCA abrió otra declaración: no se usó.")
    pedido.iva_arca = {"periodo": anterior, "presentada": fecha(fila[4]) or "", "disponible": None, "compensado": 0.0,
                       **leer_declaracion(hoja.evaluate(_PARES))}
    pedido.avisar(f"Leído: declaración de IVA de {mes}")
    return max(f"{f[1][3:]}-{f[1][:2]}" for _, f in filas) == anterior


class _NoAbrio(FalloBot):
    """Cuentas Tributarias, o una opción de su menú, no abrió: se vuelve a entrar desde el portal."""


def _abrir_en_sct(hoja: Page, pedido: Pedido, opcion: str, marco: str) -> Frame:
    """Las opciones del menú abren adentro de la página, en un marco."""
    enlace = hoja.locator("a[nodetype]").filter(has_text=re.compile(rf"^\s*{opcion}\s*$")).first
    # Si se toca antes de que ARCA termine de preparar el menú, la página queda en blanco.
    esperar_red(hoja)
    hoja.wait_for_timeout(5000)
    if enlace.count():
        enlace.dispatch_event("click")
        antes = None
        for _ in range(12):
            pedido.seguir()
            hoja.wait_for_timeout(2000)
            esperar_red(hoja)
            hallado = next((f for f in hoja.frames if f"/{marco}/" in f.url and not f.is_detached()), None)
            # El marco se arma de nuevo mientras carga: se usa cuando queda quieto.
            if hallado and hallado is antes:
                return hallado
            antes = hallado
            if not enlace.count():
                break  # En blanco.
    raise _NoAbrio(f"Cuentas Tributarias no abrió «{opcion}». Puede estar lento: probá de nuevo.")


def _elegido(hoja: Page) -> str:
    return hoja.locator(_CUIT_SCT).first.evaluate("e => e.selectedOptions[0].text.trim()")


def _en_la_empresa(hoja: Page, pedido: Pedido) -> None:
    """Espera a que abra Cuentas Tributarias y se asegura de estar en la empresa del cliente."""
    cuits, ingreso = hoja.locator(_CUIT_SCT).first, hoja.locator("id=F1:username")
    cual = esperar_alguno(hoja, pedido, cuits, ingreso, segundos=40)
    if cual == 1:
        # A veces ARCA pierde la sesión al pasar del portal al servicio. Se le da un momento por si solo está de paso.
        cual = esperar_alguno(hoja, pedido, cuits, segundos=5)
        if cual is None:
            raise _NoAbrio("ARCA volvió a pedir la clave al abrir Cuentas Tributarias. Probá de nuevo en un rato.")
    if cual is None:
        raise _NoAbrio("Cuentas Tributarias no terminó de abrir. Puede estar lento: probá de nuevo.")
    if _elegido(hoja) != pedido.cuit:
        if pedido.cuit not in cuits.locator("option").evaluate_all("els => els.map(e => e.text.trim())"):
            raise FalloBot(f"El usuario de ARCA no tiene al CUIT {pedido.cuit} en Cuentas Tributarias. Revisá que tenga delegado el servicio.")
        # Elegir recarga la página entera.
        with hoja.expect_navigation(timeout=60000):
            cuits.select_option(label=pedido.cuit)
        esperar_red(hoja)
    if _elegido(hoja) != pedido.cuit:
        raise FalloBot("Cuentas Tributarias no cambió a la empresa del cliente: no se leyó nada.")


def _abrir_opcion(page: Page, pedido: Pedido, opcion: str, marco: str) -> tuple[Page, Frame]:
    for intento in (1, 2, 3):
        pedido.paso(f"Abriendo {_SCT}")
        hoja = _servicio(page, _SCT)
        try:
            _en_la_empresa(hoja, pedido)
            return hoja, _abrir_en_sct(hoja, pedido, opcion, marco)
        except _NoAbrio:
            if intento == 3:
                raise
            pedido.paso("Cuentas Tributarias no contestó: se abre de nuevo")
            hoja.close()
            page.bring_to_front()
    raise AssertionError


def _cuentas(page: Page, pedido: Pedido) -> None:
    hoja, marco = _abrir_opcion(page, pedido, "Compensación", "compensaciones")
    pedido.paso("Mirando el saldo de IVA disponible")
    continuar = _boton(marco, "continuar").first
    if esperar_alguno(hoja, pedido, continuar) is None:
        raise FalloBot("Cuentas Tributarias no mostró el saldo disponible.")
    continuar.click(timeout=60000)  # Solo pasa a la lista de saldos.
    disponible = None
    for _ in range(30):
        pedido.seguir()
        hoja.wait_for_timeout(1000)
        disponible = saldo_disponible(marco.evaluate("() => document.body.innerText"),
                                      marco.locator("header").filter(has_text="Saldo a Favor de Libre Disponibilidad").all_inner_texts())
        if disponible is not None:
            break
    if disponible is None:
        raise FalloBot("Cuentas Tributarias no terminó de mostrar los saldos a favor. Probá de nuevo.")
    # Se comprueba otra vez: el saldo de otra empresa sería peor que ninguno.
    if _elegido(hoja) != pedido.cuit:
        raise FalloBot("Cuentas Tributarias cambió de empresa: no se usó el saldo.")
    pedido.iva_arca = comparar(pedido.iva_arca or {}, disponible)
    if pedido.iva_arca["disponible"] is None:
        raise FalloBot("El saldo de IVA de Cuentas Tributarias es mayor que el de la declaración: se usa el de la declaración. Revisalo en ARCA.")
    pedido.avisar("Leído: saldo de IVA disponible")


def bajar(pedido: Pedido) -> None:
    with navegador(pedido) as page:
        _entrar(page, pedido)
        ultima = _portal_iva(page, pedido)
        if not (pedido.iva_arca or {}).get("libre"):
            return
        if not ultima:
            # No es una falla: Cuentas Tributarias solo muestra el saldo de hoy, que ya no es el de ese mes.
            pedido.iva_arca["posterior"] = True
            pedido.avisar("Ya hay una declaración de IVA posterior: no se mira Cuentas Tributarias")
            return
        page.bring_to_front()
        pedido.intentar("Cuentas Tributarias", page, lambda: _cuentas(page, pedido))
