"""Versión nueva de la app: se baja sola y se instala al cerrar (GitHub Releases)."""

import hashlib
import io
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from app import actualizacion as act
from app.main import app

api = TestClient(app)
CONTENIDO = b"MZ" + b"x" * 600_000
SHA = hashlib.sha256(CONTENIDO).hexdigest()
URL = f"{act.DESCARGAS}v1.1.0/{act.ASSET}"
QUIETA = {"estado": "inactivo", "porcentaje": 0, "mensaje": ""}


class Respuesta(io.BytesIO):
    def __init__(self, datos):
        super().__init__(datos)
        self.headers = {"Content-Length": str(len(datos))}


@pytest.fixture
def github(monkeypatch, tmp_path):
    """Un GitHub de mentira, con la app 1.0.0 instalada. Anota qué se pidió y qué se ejecutó."""
    estado = {"tag": "v1.1.0", "digest": "sha256:" + SHA, "url": URL, "contenido": CONTENIDO, "pedidos": [], "ejecutados": [], "cae": False}

    def pedir(url, tiempo=8):
        estado["pedidos"].append(url)
        if estado["cae"]:
            raise OSError("sin conexión")
        if url != act.API:
            return Respuesta(estado["contenido"])
        assets = [{"name": act.ASSET, "browser_download_url": estado["url"], "digest": estado["digest"]}] if estado["url"] else []
        return Respuesta(json.dumps({"tag_name": estado["tag"], "body": "- Algo nuevo", "assets": assets}).encode())

    for nombre, valor in {
        "_cache": None, "_lista": None, "_reabrir": False, "cerrar_app": None, "VERSION": "1.0.0", "CARPETA": tmp_path / "act",
        "_estado": dict(QUIETA), "_pedir": pedir, "_ejecutar": estado["ejecutados"].append,
        "puede_instalar": lambda: True, "_windows_se_apaga": lambda: False,
    }.items():
        monkeypatch.setattr(act, nombre, valor)
    return estado


def esperar():
    limite = time.monotonic() + 10
    while act.estado()["estado"] == "bajando" and time.monotonic() < limite:
        time.sleep(0.01)
    return act.estado()["estado"]


def abrir_de_nuevo(monkeypatch):
    monkeypatch.setattr(act, "_lista", None)
    monkeypatch.setattr(act, "_estado", dict(QUIETA))


def test_compara_versiones_por_numero():
    assert act.es_mas_nueva("1.4.10", "1.4.9") and act.es_mas_nueva("v1.5", "1.4.1")
    assert not act.es_mas_nueva("1.5", "1.5.0") and not act.es_mas_nueva("1.5.0", "1.5")
    assert not act.es_mas_nueva("1.4.0", "1.4.1") and not act.es_mas_nueva("1.5.0", "dev") and not act.es_mas_nueva("", "1.0")


def test_se_baja_sola_y_se_instala_al_cerrar_sin_reabrir(github):
    info = api.get("/api/actualizacion").json()
    assert info["hay_nueva"] and info["ultima"] == "1.1.0" and info["actual"] == "1.0.0" and info["notas"] == "- Algo nuevo"
    assert esperar() == "lista" and not github["ejecutados"]
    assert act.al_cerrar()
    comando = github["ejecutados"][0]
    assert comando[0].endswith(act.ASSET) and {"/SILENT", "/ESPERAR=1", "/REABRIR=0"} <= set(comando)


def test_actualizar_ahora_cierra_la_app_y_la_reabre(github):
    cerrada = threading.Event()
    act.cerrar_app = cerrada.set
    act.buscar()
    assert esperar() == "lista"
    assert api.post("/api/actualizacion/instalar").json()["estado"] == "instalando"
    assert cerrada.wait(5) and act.al_cerrar()
    assert "/REABRIR=1" in github["ejecutados"][0]


def test_con_bots_trabajando_no_se_cierra(github):
    act.cerrar_app = lambda: None
    act.buscar()
    esperar()
    with pytest.raises(act.NoSePuede, match="bots"):
        act.instalar_ahora(True)
    assert act.estado()["estado"] == "lista"


def test_no_se_vuelve_a_bajar_lo_que_ya_estaba(github, monkeypatch):
    act.buscar()
    esperar()
    abrir_de_nuevo(monkeypatch)
    act.buscar()
    assert esperar() == "lista" and github["pedidos"].count(URL) == 1


def test_si_ya_se_intento_no_insiste_en_cada_cierre(github, monkeypatch):
    # Por ejemplo, un release v1.1.0 que adentro tiene el instalador de la 1.0.0.
    act.buscar()
    esperar()
    act.al_cerrar()
    abrir_de_nuevo(monkeypatch)
    assert act.buscar()["hay_nueva"] and act.estado()["estado"] == "inactivo" and not act.al_cerrar()
    # A mano se puede probar de nuevo.
    assert api.post("/api/actualizacion/bajar").status_code == 200 and esperar() == "lista"


def test_si_el_archivo_no_coincide_no_se_ejecuta(github):
    github["contenido"] = b"otra cosa"
    act.buscar()
    assert esperar() == "error" and not act.al_cerrar() and not github["ejecutados"]


def test_si_cambia_despues_de_bajado_tampoco(github):
    act.buscar()
    esperar()
    (act.CARPETA / act.ASSET).write_bytes(b"cambiado")
    with pytest.raises(OSError):
        act.al_cerrar()
    assert not github["ejecutados"]


def test_si_windows_se_apaga_no_instala(github, monkeypatch):
    act.buscar()
    esperar()
    monkeypatch.setattr(act, "_windows_se_apaga", lambda: True)
    assert not act.al_cerrar() and not github["ejecutados"]


@pytest.mark.parametrize("cambio", [{"cae": True}, {"url": ""}, {"url": "https://otro.com/" + act.ASSET}, {"tag": "v1.0.0"}, {"digest": None}])
def test_cuando_no_se_baja_nada(github, cambio):
    github.update(cambio)
    info = act.buscar()
    assert act.estado()["estado"] == "inactivo" and not act.al_cerrar()
    # Sin huella se avisa, pero hay que bajarla a mano.
    assert info["hay_nueva"] == ("digest" in cambio) and (not info["hay_nueva"] or not info["puede_instalar"])


def test_fuera_de_la_app_instalada_solo_avisa(github, monkeypatch):
    monkeypatch.setattr(act, "puede_instalar", lambda: False)
    assert act.buscar()["hay_nueva"] and act.estado()["estado"] == "inactivo"
    assert api.post("/api/actualizacion/instalar").status_code == 400


def test_la_version_es_la_del_archivo():
    assert act.numero(act.VERSION)
