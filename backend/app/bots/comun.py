"""Lo que comparten los bots: el navegador, el avance y el botón «Cancelar».

Los bots solo entran y descargan: ninguno presenta, envía ni paga nada.
Usan el Chrome instalado en la PC con la ventana a la vista, para que la persona
pueda resolver un captcha o un código si el sitio lo pide.
"""

from __future__ import annotations

import calendar
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from playwright.sync_api import Download, Page, sync_playwright

ESPERA_PERSONA_MS = 5 * 60 * 1000


class Cancelado(Exception):
    pass


class FalloBot(Exception):
    """Un problema con explicación: el mensaje va tal cual a la pantalla."""


@dataclass
class Pedido:
    """Qué cliente y qué mes hay que bajar, y con qué cuenta."""

    cliente: str
    cuit: str
    periodo: str  # AAAA-MM
    usuario: str
    clave: str = field(repr=False)
    avisar: Callable[[str], None] = print
    cancelar: threading.Event = field(default_factory=threading.Event)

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
        self.avisar(texto)


@contextmanager
def navegador() -> Iterator[Page]:
    with sync_playwright() as p:
        chrome = p.chromium.launch(
            headless=os.environ.get("LIQUIDACION_BOT_OCULTO") == "1", channel="chrome",
            args=["--start-maximized", "--disable-extensions", "--password-store=basic"])
        try:
            contexto = chrome.new_context(no_viewport=True, accept_downloads=True)
            yield contexto.new_page()
        finally:
            chrome.close()


def contenido(descarga: Download) -> tuple[str, bytes]:
    with open(descarga.path(), "rb") as f:
        return descarga.suggested_filename, f.read()


def esperar_red(page: Page, ms: int = 15000) -> None:
    """Espera a que la página se calme; si nunca se calma, se sigue igual."""
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass
