"""Liquidación IVA e IIBB como app de escritorio de Windows.

Un solo proceso: FastAPI, que además sirve la página compilada, corre en un hilo en
127.0.0.1, y pywebview abre una ventana nativa (WebView2, que ya trae Windows).
Al cerrar la ventana se frenan los bots, se instala la versión nueva si hay una bajada
(backend/app/actualizacion.py) y termina el programa.

    Desarrollo:   python desktop.py          (antes: cd frontend; npx ng build)
    Empaquetado:  .\\build_app.ps1  ->  dist\\LiquidacionIVA\\LiquidacionIVA.exe

Instalada, los datos van a Documentos\\LiquidacionIVA\\datos, nunca a la carpeta del .exe.
"""

from __future__ import annotations

import multiprocessing
import os
import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

TITULO = "Liquidación IVA e IIBB"
ESPERA_MAX_S = 90
# Un mutex con nombre por sesión de Windows: si ya existe, hay otra ventana abierta.
MUTEX = "Local\\LiquidacionIVA-una-sola-ventana"
# Siempre el mismo puerto, si está libre: la página guarda cosas por dirección.
PUERTOS = (48527, 48528, 48529)

ARMADA = getattr(sys, "frozen", False)
RAIZ = Path(getattr(sys, "_MEIPASS", "")) if ARMADA else Path(__file__).resolve().parent
PERSONAL = Path.home() / "Documents" / "LiquidacionIVA" if ARMADA else RAIZ / "backend"

PANTALLA_CARGA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><style>
  html,body{height:100%;margin:0}
  body{display:flex;align-items:center;justify-content:center;flex-direction:column;gap:18px;
    font-family:"Segoe UI",system-ui,sans-serif;color:#fff;
    background:linear-gradient(135deg,#0f2a5c 0%,#1e40af 55%,#0e7490 100%)}
  h1{font-size:26px;font-weight:600;margin:0}
  p{margin:0;opacity:.8;font-size:14px}
  .v{position:fixed;bottom:14px;font-size:12px;opacity:.6}
  .r{width:38px;height:38px;border:4px solid rgba(255,255,255,.25);border-top-color:#fff;
    border-radius:50%;animation:g 0.9s linear infinite}
  @keyframes g{to{transform:rotate(360deg)}}
</style></head><body>
  <div class="r"></div>
  <h1>Liquidación IVA e IIBB</h1>
  <p>Abriendo…</p>
  <p class="v">__VERSION__</p>
</body></html>"""


def _version() -> str:
    archivo = RAIZ / "VERSION"
    return f"Versión {archivo.read_text(encoding='utf-8').strip()}" if archivo.is_file() else ""


def _salidas_sin_consola() -> None:
    """Con --noconsole, sys.stdout/stderr son None y cualquier print o log a
    consola rompe (uvicorn, Playwright). Se mandan a nul."""
    nulo = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 - vive lo que vive el proceso
    if sys.stdout is None:
        sys.stdout = nulo
    if sys.stderr is None:
        sys.stderr = nulo


def _ya_hay_una_abierta() -> bool:
    """True si otra instancia tiene el mutex; en ese caso trae su ventana al frente.

    El handle del mutex queda abierto (en `_MUTEX_HANDLE`) mientras vive el
    proceso; Windows lo libera solo al salir."""
    if os.name != "nt":
        return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    user32 = ctypes.windll.user32
    global _MUTEX_HANDLE
    _MUTEX_HANDLE = kernel32.CreateMutexW(None, False, MUTEX)
    if kernel32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS
        return False
    hwnd = user32.FindWindowW(None, TITULO)
    if hwnd:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE: si estaba minimizada
        user32.SetForegroundWindow(hwnd)
    return True


_MUTEX_HANDLE = None


def _puerto_libre() -> int:
    for puerto in (*PUERTOS, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", puerto))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError("No hay ningún puerto libre.")


def _esperar_servidor(url: str, servidor_vivo) -> bool:
    """True cuando /api/descarga responde; False si el servidor murió o pasó el tiempo."""
    limite = time.monotonic() + ESPERA_MAX_S
    while time.monotonic() < limite:
        if not servidor_vivo():
            return False
        try:
            with urllib.request.urlopen(f"{url}/api/descarga", timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.15)
    return False


def _avisar_error(texto: str) -> None:
    """Sin consola no hay dónde leer un error: se muestra una ventana de Windows."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, texto, TITULO, 0x10)
    except Exception:
        print(texto, file=sys.stderr)


class _Backend:
    """FastAPI en un hilo. Arranca con la ventana ya visible."""

    def __init__(self) -> None:
        self.servidor = None
        self.hilo: threading.Thread | None = None

    def arrancar(self, ventana) -> None:
        # Se importa recién acá (es lo que tarda), con la pantalla de carga a la vista.
        try:
            os.environ.setdefault("LIQUIDACION_DATOS", str(PERSONAL / "datos"))
            os.environ.setdefault("LIQUIDACION_WEB", str(RAIZ / "web" if ARMADA else RAIZ / "frontend" / "dist" / "liquidacion" / "browser"))
            if not ARMADA:
                sys.path.insert(0, str(RAIZ / "backend"))
            import uvicorn

            from app.main import app

            puerto = _puerto_libre()
        except Exception as e:  # noqa: BLE001 - sin consola, se avisa y se cierra
            _avisar_error(f"No se pudo iniciar {TITULO}.\n\n{e}")
            ventana.destroy()
            return
        url = f"http://127.0.0.1:{puerto}"
        self.servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_config=None, log_level="warning", access_log=False))
        self.hilo = threading.Thread(target=self.servidor.run, name="uvicorn", daemon=True)
        self.hilo.start()
        if not _esperar_servidor(url, self.hilo.is_alive):
            _avisar_error(f"No se pudo iniciar {TITULO}. Cerrala y probá de nuevo.")
            ventana.destroy()
            return
        from app import actualizacion

        actualizacion.cerrar_app = ventana.destroy
        ventana.load_url(url)

    def detener(self) -> None:
        if self.servidor is None:
            return
        from app import descargas

        # Que no quede una ventana de Chrome abierta con una sesión iniciada.
        descargas.cancelar()
        limite = time.monotonic() + 10
        while descargas.estado()["activa"] and time.monotonic() < limite:
            time.sleep(0.2)
        self.servidor.should_exit = True
        self.hilo.join(timeout=5)
        from app import actualizacion

        try:
            actualizacion.al_cerrar()
        except OSError as e:
            _avisar_error(f"No se pudo instalar la versión nueva ({e}).\n\nLa app sigue como estaba.")


# --- Descargas -----------------------------------------------------------------------
# Varias descargas seguidas van a la carpeta
# elegida para la primera, sin volver a preguntar.
RAFAGA_S = 4.0


def _carpeta_descargas() -> str:
    from pathlib import Path

    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
        ) as clave:
            return winreg.QueryValueEx(clave, "{374DE290-123F-4565-9164-39C4925E467B}")[0]
    except Exception:  # noqa: BLE001 - sin registro, la de siempre
        return str(Path.home() / "Downloads")


def _ruta_libre(carpeta: str, nombre: str) -> str:
    """`carpeta/nombre`, o `nombre (2).ext`, `(3)`… si ya existe (no pisar nada sin preguntar)."""
    from pathlib import Path

    destino = Path(carpeta) / nombre
    n = 2
    while destino.exists():
        destino = Path(carpeta) / f"{Path(nombre).stem} ({n}){Path(nombre).suffix}"
        n += 1
    return str(destino)


def _avisar_al_terminar(edge_chrome, operacion) -> None:
    """Cuando el archivo termina de guardarse (o falla), la página muestra el aviso con la carpeta."""
    import json

    def cambio(_sender, _args):
        try:
            estado = str(operacion.State)
            if estado == "Completed":
                detalle = {"ruta": str(operacion.ResultFilePath)}
            elif estado == "Interrupted" and str(operacion.InterruptReason) != "UserCanceled":
                detalle = {"error": str(operacion.InterruptReason)}
            else:
                return
            evento = json.dumps({"detail": detalle})
            edge_chrome.webview.ExecuteScriptAsync(f"window.dispatchEvent(new CustomEvent('lq-guardado', {evento}))")
        except Exception:  # noqa: BLE001 - el aviso nunca frena la descarga
            pass

    try:
        operacion.StateChanged += cambio
    except Exception:  # noqa: BLE001 - sin aviso, pero la descarga sigue
        pass


def _instalar_descargas() -> None:
    """Reemplaza cómo pywebview maneja las descargas en WebView2.

    - Pregunta dónde guardar y RESPETA lo elegido. pywebview abría «Guardar como»
      adentro del evento sin diferirlo; WebView2 no esperaba la respuesta y el
      archivo terminaba en Descargas aunque se eligiera otra carpeta.
    - La próxima vez el diálogo abre en la última carpeta elegida.
    """
    from webview import settings as webview_settings
    from webview.platforms import edgechromium as edge

    WinForms = edge.WinForms
    estado = {"carpeta": None, "hasta": 0.0}

    def on_download_starting(self, sender, args):
        if not webview_settings["ALLOW_DOWNLOADS"]:
            args.Cancel = True
            return
        args.Handled = True  # sin el panel de descargas de Edge
        nombre = os.path.basename(str(args.ResultFilePath))
        _avisar_al_terminar(self, args.DownloadOperation)

        if estado["carpeta"] and time.monotonic() < estado["hasta"]:
            args.ResultFilePath = _ruta_libre(estado["carpeta"], nombre)
            estado["hasta"] = time.monotonic() + RAFAGA_S
            return

        diferido = args.GetDeferral()

        def preguntar():
            try:
                dialogo = WinForms.SaveFileDialog()
                dialogo.Title = "Guardar archivo"
                dialogo.InitialDirectory = estado["carpeta"] or _carpeta_descargas()
                dialogo.FileName = nombre
                ext = os.path.splitext(nombre)[1]
                dialogo.Filter = (f"Archivo {ext}|*{ext}|" if ext else "") + "Todos los archivos (*.*)|*.*"
                dialogo.OverwritePrompt = True
                if dialogo.ShowDialog(self.form) == WinForms.DialogResult.OK:
                    args.ResultFilePath = dialogo.FileName
                    estado["carpeta"] = os.path.dirname(str(dialogo.FileName))
                    estado["hasta"] = time.monotonic() + RAFAGA_S
                else:
                    args.Cancel = True
                    estado["hasta"] = 0.0
            except Exception:  # noqa: BLE001 - que la descarga no quede colgada
                args.Cancel = True
            finally:
                diferido.Complete()

        # Después de devolver el evento (diferido): el diálogo modal adentro del
        # evento es justo lo que hacía que WebView2 ignorara la ruta elegida.
        self.form.BeginInvoke(edge.Action(preguntar))

    edge.EdgeChrome.on_download_starting = on_download_starting


def main() -> int:
    _salidas_sin_consola()
    if _ya_hay_una_abierta():
        return 0

    import webview

    if os.name == "nt":
        _instalar_descargas()
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

    backend = _Backend()
    ventana = webview.create_window(TITULO, html=PANTALLA_CARGA.replace("__VERSION__", _version()), width=1360, height=860, min_size=(1024, 680), text_select=True)
    # Bloquea hasta que se cierra la ventana.
    webview.start(backend.arrancar, ventana, private_mode=False, storage_path=str(PERSONAL / ("webview" if ARMADA else "datos/webview")))
    backend.detener()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    codigo = main()
    # Un bot colgado no puede retener el programa después de cerrar la ventana.
    os._exit(codigo)
