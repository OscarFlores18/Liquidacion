"""Versión nueva de la app de escritorio: la busca en GitHub Releases y la instala sola.

Con la app abierta se pregunta por el último release. Si es más nuevo, se baja
``LiquidacionIVA-Setup.exe`` sin molestar y se instala al cerrar la app. Quien no quiere
esperar toca «Actualizar ahora»: la app se cierra, se instala encima y se vuelve a abrir.

Solo en la app instalada de Windows, solo desde los releases de este repo y solo si la
huella (SHA-256) que publica GitHub coincide con la del archivo bajado.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

REPO = "OscarFlores18/Liquidacion"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DESCARGAS = f"https://github.com/{REPO}/releases/download/"
ASSET = "LiquidacionIVA-Setup.exe"
CACHE_S = 30 * 60

CARPETA = Path(tempfile.gettempdir()) / "LiquidacionIVA-actualizacion"

_lock = threading.Lock()
_cache: tuple[float, dict] | None = None
_estado: dict = {"estado": "inactivo", "porcentaje": 0, "mensaje": ""}
_lista: dict | None = None  # el instalador ya bajado y comprobado
_reabrir = False

# Cómo se cierra la ventana: lo pone desktop.py.
cerrar_app = None


class NoSePuede(ValueError):
    """Un motivo para mostrarle a la persona."""


def _version() -> str:
    raiz = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[2]
    try:
        return (raiz / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "dev"


VERSION = _version()


def numero(version: str) -> tuple[int, ...]:
    """«v1.4.10» → (1, 4, 10, 0). «1.5» y «1.5.0» son la misma."""
    partes = [int(n) for n in re.findall(r"\d+", str(version or ""))[:4]]
    return tuple(partes + [0] * (4 - len(partes))) if partes else ()


def es_mas_nueva(ultima: str, actual: str) -> bool:
    a, b = numero(ultima), numero(actual)
    return bool(a) and bool(b) and a > b


def puede_instalar() -> bool:
    """Solo la copia que dejó el instalador: la de dist no se actualiza sola."""
    return os.name == "nt" and getattr(sys, "frozen", False) and Path(sys.executable).with_name("unins000.exe").is_file()


def _pedir(url: str, tiempo: float = 8):
    return urllib.request.urlopen(urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "LiquidacionIVA-actualizador"}), timeout=tiempo)


def _url_valida(url: str) -> bool:
    return url.startswith(DESCARGAS) and url.endswith(f"/{ASSET}")


def _sha256_de(digest) -> str:
    """«sha256:ABC…» → «abc…»; otro formato o nada → «»."""
    algoritmo, _, valor = str(digest or "").partition(":")
    valor = valor.strip().lower()
    return valor if algoritmo.lower() == "sha256" and re.fullmatch(r"[0-9a-f]{64}", valor) else ""


def _ultimo_release() -> dict:
    with _pedir(API) as r:
        datos = json.loads(r.read().decode("utf-8"))
    asset = next((a for a in datos.get("assets") or [] if a.get("name") == ASSET), {})
    url = str(asset.get("browser_download_url") or "")
    return {
        "ultima": str(datos.get("tag_name") or "").lstrip("vV"),
        "notas": str(datos.get("body") or "").strip()[:2000],
        "pagina": datos.get("html_url"),
        "descarga": url if _url_valida(url) else "",
        "sha256": _sha256_de(asset.get("digest")),
    }


def _release(forzar: bool) -> dict:
    global _cache
    with _lock:
        guardado = _cache
    if not forzar and guardado and time.monotonic() - guardado[0] < CACHE_S:
        return guardado[1]
    try:
        release = _ultimo_release()
    except Exception:  # noqa: BLE001 - sin internet o con GitHub caído no se molesta a nadie
        release = {}
    with _lock:
        _cache = (time.monotonic(), release)
    return release


def buscar(forzar: bool = False) -> dict:
    """¿Hay versión nueva? En la app instalada, además, empieza a bajarla."""
    release = _release(forzar)
    ultima = release.get("ultima") or ""
    info = {
        "actual": VERSION,
        "ultima": ultima or None,
        "hay_nueva": es_mas_nueva(ultima, VERSION) and bool(release.get("descarga")),
        "notas": release.get("notas") or "",
        "pagina": release.get("pagina"),
        "puede_instalar": puede_instalar() and bool(release.get("sha256")),
    }
    inactivo = estado()["estado"] == "inactivo"
    if puede_instalar() and ultima and not info["hay_nueva"] and inactivo:
        shutil.rmtree(CARPETA, ignore_errors=True)  # quedó de la actualización anterior
    # Si ya se instaló esa versión y sigue la de antes, no se insiste en cada cierre.
    if info["hay_nueva"] and info["puede_instalar"] and inactivo and _intentada() != ultima:
        bajar()
    return info


def estado() -> dict:
    with _lock:
        return dict(_estado)


def _poner(**cambios) -> None:
    with _lock:
        _estado.update(cambios)


def bajar() -> dict:
    """Baja el instalador en segundo plano. Si ya está bajando o listo, no hace nada."""
    with _lock:
        release = _cache[1] if _cache else {}
        if _estado["estado"] in ("bajando", "lista", "instalando"):
            return dict(_estado)
        _estado.update(estado="bajando", porcentaje=0, mensaje="")
    threading.Thread(target=_bajar, args=(release,), name="actualizacion", daemon=True).start()
    return estado()


def _huella(archivo: Path) -> str:
    with open(archivo, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _bajar(release: dict) -> None:
    global _lista
    destino = CARPETA / ASSET
    try:
        CARPETA.mkdir(parents=True, exist_ok=True)
        # Bajado en otra apertura y no instalado: no se baja de nuevo.
        if not destino.is_file() or _huella(destino) != release["sha256"]:
            parcial = CARPETA / "bajando.tmp"
            with _pedir(release["descarga"], 60) as r, open(parcial, "wb") as f:
                total, bajado = int(r.headers.get("Content-Length") or 0), 0
                while bloque := r.read(1024 * 256):
                    f.write(bloque)
                    bajado += len(bloque)
                    if total:
                        _poner(porcentaje=min(99, bajado * 100 // total))
            if _huella(parcial) != release["sha256"]:
                parcial.unlink(missing_ok=True)
                raise OSError("lo que se bajó no coincide con lo publicado")
            os.replace(parcial, destino)
    except Exception as e:  # noqa: BLE001
        _poner(estado="error", mensaje=f"No se pudo bajar la versión nueva ({e}). Se vuelve a probar la próxima vez que abras la app.")
        return
    _lista = {"archivo": destino, "sha256": release["sha256"], "ultima": release["ultima"]}
    _poner(estado="lista", porcentaje=100)


def instalar_ahora(bots_trabajando: bool) -> dict:
    """Cierra la app; al cerrarse, `al_cerrar` instala y la vuelve a abrir."""
    global _reabrir
    if not puede_instalar() or cerrar_app is None:
        raise NoSePuede("Solo la app instalada se puede actualizar sola.")
    if bots_trabajando:
        raise NoSePuede("Hay bots trabajando: esperá a que terminen para actualizar.")
    if estado()["estado"] != "lista":
        raise NoSePuede("La versión nueva todavía no terminó de bajar.")
    _reabrir = True
    _poner(estado="instalando")
    # Un momento, para que la pantalla llegue a decir que se está instalando.
    threading.Timer(1.5, cerrar_app).start()
    return estado()


def _intentada() -> str:
    try:
        return (CARPETA / "intento.txt").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _windows_se_apaga() -> bool:
    import ctypes

    return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))  # SM_SHUTTINGDOWN


def al_cerrar() -> bool:
    """Con la ventana ya cerrada: si hay una versión bajada, arranca su instalador."""
    if not _lista or _windows_se_apaga():
        return False
    archivo: Path = _lista["archivo"]
    if _huella(archivo) != _lista["sha256"]:
        raise OSError("el instalador bajado cambió")
    (CARPETA / "intento.txt").write_text(_lista["ultima"], encoding="utf-8")
    _ejecutar([str(archivo), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/NORESTARTAPPLICATIONS",
               "/ESPERAR=1", f"/REABRIR={int(_reabrir)}"])
    return True


def _ejecutar(comando: list[str]) -> None:
    import ctypes

    # El instalador no tiene que usar las DLL de la app: son las que va a reemplazar.
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(comando, cwd=CARPETA, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
