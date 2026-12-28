"""Lo que comparten los bots: el navegador, el avance y el botón «Cancelar».

Los bots solo entran y descargan: ninguno presenta, envía ni paga nada.
Usan el Chrome instalado en la PC con la ventana a la vista, para que la persona
pueda resolver un captcha o un código si el sitio lo pide.
"""

from __future__ import annotations

import calendar
import io
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image
from playwright.sync_api import Download, Error, Locator, Page, Request, sync_playwright

ESPERA_PERSONA_MS = 5 * 60 * 1000
SIFERE = "app1.comarb.gob.ar"


class Cancelado(Exception):
    pass


class FalloBot(Exception):
    """Un problema con explicación: el mensaje va tal cual a la pantalla."""


class PidePersona(FalloBot):
    """El sitio pide algo que tiene que completar una persona y Chrome está oculto: se vuelve a correr a la vista."""


@dataclass
class Pedido:
    """Qué cliente y qué mes hay que bajar, y con qué cuenta."""

    cliente: str
    cuit: str
    periodo: str  # AAAA-MM
    usuario: str
    clave: str = field(repr=False)
    jurisdicciones: list[int] = field(default_factory=list)
    # Si hay que bajar las retenciones de tarjetas de SIFERE.
    sirtac: bool = False
    # Chrome a la vista. Si no, trabaja oculto, sin ventana ni pestaña.
    visible: bool = False
    avisar: Callable[[str], None] = print
    cancelar: threading.Event = field(default_factory=threading.Event)
    # Lo que se va logrando: si el bot frena a mitad de camino, esto igual se carga.
    bajados: list[tuple[str, bytes]] = field(default_factory=list)
    sin_datos: set[str] = field(default_factory=set)
    problemas: list[str] = field(default_factory=list)
    # DDJJ de IIBB presentadas: {901: {"202609": saldo a favor}}. Negativo si dio a pagar.
    ddjj: dict[int, dict[str, float]] = field(default_factory=dict)
    # Si liquida IVA: el monotributista no.
    iva: bool = True
    por_provincia: bool = True  # Ventas por Provincia: reparte IIBB, la proyección de IVA no lo usa.
    # Saldos de IVA a favor del mes anterior, según Xubio: (técnico, libre disponibilidad).
    saldos_iva: tuple[float, float] | None = None
    # La declaración de IVA del mes anterior presentada en ARCA y lo que queda de su saldo (arca_iva.py).
    iva_arca: dict | None = None
    # Lo que dice el Padrón Web: {921: (alta, cese)}, con fechas ISO.
    padron: dict[int, tuple[str | None, str | None]] = field(default_factory=dict)
    ultimo_paso: str = ""
    captura: bytes | None = None
    # Por dónde pasó la pestaña que no abrió; sin los parámetros, que llevan el pase de ingreso.
    recorrido: list[str] = field(default_factory=list)
    ultima_url: str = field(default="", repr=False)
    desde_cuando: float = 0.0

    @property
    def anio(self) -> str:
        return self.periodo[:4]

    @property
    def mes(self) -> str:
        return self.periodo[5:]

    @property
    def desde(self) -> str:
        return f"01/{self.mes}/{self.anio}"

    @property
    def hasta(self) -> str:
        return f"{calendar.monthrange(int(self.anio), int(self.mes))[1]:02d}/{self.mes}/{self.anio}"

    def seguir(self) -> None:
        """Frena ahí si se apretó «Cancelar»."""
        if self.cancelar.is_set():
            raise Cancelado

    def paso(self, texto: str) -> None:
        self.seguir()
        self.ultimo_paso = texto
        self.avisar(texto)

    def bajado(self, nombre: str, datos: bytes, que: str) -> None:
        self.bajados.append((nombre, datos))
        self.avisar(f"Bajado: {que}")

    def fotografiar(self, page: Page) -> None:
        """La pantalla donde frenó, debajo de las anteriores. Las claves se ven como puntos: el sitio las tapa."""
        try:
            # La última pestaña es la del servicio que se estaba usando.
            nueva = page.context.pages[-1].screenshot(type="jpeg", quality=60, timeout=5000)
            if self.captura:
                partes = [Image.open(io.BytesIO(x)) for x in (self.captura, nueva)]
                junta = Image.new("RGB", (max(p.width for p in partes), sum(p.height for p in partes) + 12), "#004874")
                junta.paste(partes[0], (0, 0))
                junta.paste(partes[1], (0, partes[0].height + 12))
                salida = io.BytesIO()
                junta.save(salida, "JPEG", quality=70)
                nueva = salida.getvalue()
            self.captura = nueva
        except Exception:
            pass

    def intentar(self, que: str, page: Page, tarea: Callable[[], object]) -> None:
        """Un tramo que puede fallar sin frenar a los demás."""
        try:
            tarea()
        except (Cancelado, PidePersona):
            raise
        except Exception as e:
            if ventana_cerrada(e):
                raise
            self.fotografiar(page)
            motivo = explicar(e, self.ultimo_paso)
            self.problemas.append(f"{que}: {motivo}")
            self.avisar(f"Falló {que}, se sigue con lo demás")


def ventana_cerrada(e: Exception) -> bool:
    return type(e).__name__ == "TargetClosedError" or "has been closed" in str(e)


def explicar(e: Exception, paso: str) -> str:
    """El error en castellano. Nunca el texto técnico: puede traer lo que se escribió en un campo."""
    if isinstance(e, FalloBot):
        return str(e.args[0])
    if ventana_cerrada(e):
        return "Se cerró la ventana de Chrome antes de terminar. Probá de nuevo y dejala abierta hasta que el bot la cierre."
    donde = f" en el paso «{paso}»" if paso else ""
    if type(e).__name__ == "TimeoutError":
        return f"El sitio no respondió{donde}: puede estar lento o caído, pedir algo en pantalla o haber cambiado."
    if "net::ERR" in str(e):
        return f"No se pudo abrir el sitio{donde}: revisá la conexión a internet."
    return f"El sitio no respondió como se esperaba{donde} ({type(e).__name__})."


def _anotar(pedido: Pedido, r: Request) -> None:
    if r.is_navigation_request():
        try:
            if r.frame.parent_frame:
                return
        except Error:
            pass  # Una pestaña que recién se abre todavía no tiene marco.
        pedido.ultima_url, pedido.desde_cuando = r.url, time.monotonic()
        pedido.recorrido = [*pedido.recorrido[-11:], f"{r.method} {re.split('[?#;]', r.url)[0]}"]


class _PasarAHttps(BaseHTTPRequestHandler):
    """Contesta «es la misma dirección, pero https». No guarda ni mira nada de lo que pasa."""

    def _pasar(self) -> None:
        self.send_response(307)  # Con 307 el navegador repite el mismo pedido, también si es un formulario.
        self.send_header("Location", f"https://{self.headers.get('Host', '').split(':')[0]}{self.path}")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    do_GET = do_POST = do_HEAD = _pasar  # noqa: N815

    def log_message(self, *_) -> None:
        pass


@contextmanager
def _atajo_https() -> Iterator[str]:
    """SIFERE manda a su dirección por http, donde no contesta: cada vez eran 21 segundos de espera.
    Chrome busca esa dirección en esta PC, que lo pasa enseguida a https, donde sí contesta."""
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), _PasarAHttps)
    servidor.daemon_threads = True
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        yield f"--host-resolver-rules=MAP {SIFERE}:80 127.0.0.1:{servidor.server_port}"
    finally:
        servidor.shutdown()
        servidor.server_close()


# Los bots trabajan con Chrome oculto, sin ventana, menos el de la proyección (descargas.py). Si un sitio pide algo a una persona, se vuelve a correr a la vista.
# Para verlos trabajar siempre: LIQUIDACION_BOT_VISIBLE=1.
_VISIBLE = os.environ.get("LIQUIDACION_BOT_VISIBLE") == "1"


def mostrar_ventana(page: Page, pedido: Pedido) -> None:
    """Hace falta que alguien complete algo: si Chrome está oculto, se corta para volver a abrirlo a la vista."""
    if not (pedido.visible or _VISIBLE):
        raise PidePersona("El sitio pide algo que tiene que completar una persona.")
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass


def correr(pedido: Pedido, tarea: Callable[[], object]) -> None:
    """Corre el bot oculto; si el sitio pide una persona, lo corre de nuevo con Chrome a la vista."""
    try:
        tarea()
    except PidePersona:
        pedido.visible = True
        pedido.paso("Pide algo que tiene que completar una persona: se abre Chrome para que lo hagas")
        tarea()


@contextmanager
def navegador(pedido: Pedido) -> Iterator[Page]:
    visible = pedido.visible or _VISIBLE
    with _atajo_https() as atajo, sync_playwright() as p:
        chrome = p.chromium.launch(
            headless=not visible, channel="chrome",
            args=[*(["--start-maximized"] if visible else ["--window-size=1400,900"]), "--disable-extensions", "--password-store=basic", atajo])
        # Oculto, Chrome se presenta como «HeadlessChrome»: se le pone el nombre de siempre.
        sin_ventana = {} if visible else {
            "user_agent": f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{chrome.version} Safari/537.36",
            "viewport": {"width": 1400, "height": 900}}
        try:
            contexto = chrome.new_context(**(sin_ventana or {"no_viewport": True}), accept_downloads=True)
            contexto.on("request", lambda r: _anotar(pedido, r))
            try:
                yield contexto.new_page()
            except Cancelado:
                raise
            except Exception:
                if contexto.pages and not pedido.captura:
                    pedido.fotografiar(contexto.pages[-1])
                raise
        finally:
            chrome.close()


def contenido(descarga: Download) -> tuple[str, bytes]:
    with open(descarga.path(), "rb") as f:
        return descarga.suggested_filename, f.read()


def elegir_cuit(page: Page, selector: str, cuit: str, sitio: str) -> None:
    """Elige al cliente en la lista de representados; si no está, lo dice con todas las letras."""
    page.wait_for_selector(selector, timeout=60000)
    opciones = page.locator(f"{selector} option")
    for _ in range(20):  # la lista puede tardar un momento en llenarse
        valores = opciones.evaluate_all("els => els.map(e => [e.value, e.textContent || ''])")
        for valor, texto in valores:
            if cuit in re.sub(r"\D", "", valor) or cuit in re.sub(r"[^\d ]", "", texto).split():
                page.select_option(selector, value=valor)
                return
        page.wait_for_timeout(500)
    raise FalloBot(f"El usuario con el que se entró a {sitio} no tiene al CUIT {cuit} entre sus representados. "
                   "Revisá el CUIT del cliente y que tenga delegado el servicio.")


def ir(page: Page, pedido: Pedido, url: str, espera: str = "load") -> None:
    """Abre una dirección. Estos sitios a veces no contestan un momento: se vuelve a probar."""
    for intento in (1, 2, 3):
        pedido.seguir()
        try:
            page.goto(url, timeout=60000, wait_until=espera)  # type: ignore[arg-type]
            return
        except Error as e:
            if ventana_cerrada(e) or intento == 3:
                raise
            pedido.avisar("El sitio no contestó: se prueba de nuevo")
            page.wait_for_timeout(3000)


def a_https(page: Page, pedido: Pedido) -> None:
    """Por si el atajo a https no alcanzó y la pestaña quedó esperando en la dirección por http."""
    if pedido.ultima_url.startswith("http://") and time.monotonic() - pedido.desde_cuando > 6:
        ir(page, pedido, pedido.ultima_url.replace("http://", "https://", 1))


def caida(page: Page) -> bool:
    """La pestaña muestra «No se puede acceder a este sitio web»."""
    return page.url.startswith("chrome-error:")


def esperar_alguno(page: Page, pedido: Pedido, *opciones: Locator, segundos: int = 60) -> int | None:
    """Espera a que se vea alguno y dice cuál (None si ninguno). Mirar una sola vez no alcanza:
    estas páginas terminan de dibujarse después de cargar."""
    for _ in range(segundos * 2):
        pedido.seguir()
        a_https(page, pedido)
        for i, opcion in enumerate(opciones):
            if opcion.is_visible():
                return i
        if caida(page):
            return None
        page.wait_for_timeout(500)
    return None


def esperar_red(page: Page, ms: int = 15000) -> None:
    """Espera a que la página se calme; si nunca se calma, se sigue igual."""
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass
