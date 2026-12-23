"""Vista previa de un archivo cargado: lo que se leyó y el archivo tal como vino."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

from .calculo import ALICUOTAS_IVA, CERO, dec, nombre_jurisdiccion
from .lectores import CLASES, MAX_DESCOMPRIMIDO, _hojas, _texto_pdf

MAX_FILAS, MAX_COLUMNAS = 400, 40


def leido(liq: dict, clase: str) -> dict:
    """Los registros que se tomaron del archivo, con su total y los que son de otro mes."""
    if clase in ("ventas", "compras"):
        columnas = ["Fecha", "Tipo", "Comprobante", "Cliente" if clase == "ventas" else "Proveedor", "CUIT", "Neto", "IVA", "No gravado", "Total"]
        filas = []
        for f in liq["comprobantes"][clase]:
            neto, iva = (sum((dec(f[k].get(a)) for a in ALICUOTAS_IVA), CERO) for k in ("neto", "iva"))
            filas.append([f["fecha"], f["tipo"], f["numero"], f["nombre"], f["cuit"], neto, iva, dec(f["no_gravado"]), dec(f["total"])])
        importes = 4
    elif clase == "ventas_provincia":
        columnas = ["Fecha", "Documento", "Cliente", "CUIT", "Provincia", "Neto"]
        filas = [[p["fecha"], p["documento"], p["nombre"], p["cuit"], p["provincia"], dec(p["neto"])] for p in liq["comprobantes"].get("provincias", [])]
        importes = 1
    else:
        columnas = ["Fecha", "Agente", "CUIT", "Comprobante", "Impuesto", "Tipo", "Importe"]
        tipos = {"percepcion": "Percepción", "retencion": "Retención", "recaudacion": "Recaudación"}
        filas = [[m["fecha"], m["nombre"], m["cuit"], m["numero"], "IVA" if m["impuesto"] == "IVA" else nombre_jurisdiccion(int(m["impuesto"])),
                  tipos.get(m["tipo"], m["tipo"]), dec(m["importe"])] for m in liq["movimientos"] if m["clase"] == clase]
        importes = 1
    n = len(columnas) - importes
    return {
        "columnas": columnas, "importes": importes, "filas": filas,
        "totales": [sum((f[i] for f in filas), CERO) for i in range(n, len(columnas))],
        "otro_mes": [i for i, f in enumerate(filas) if f[0] and not f[0].startswith(liq["periodo"])],
    }


def _escribir(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, float):
        # Un CUIT o un número de comprobante llega como 30500000015.0: no es un importe.
        return str(int(valor)) if valor == int(valor) and abs(valor) >= 1e9 else f"{valor:,.2f}".replace(",", "#").replace(".", ",").replace("#", ".")
    return str(valor)


def _tabla(nombre: str, filas: list[list]) -> dict:
    ancho = min(max((i + 1 for f in filas for i, v in enumerate(f) if v not in (None, "")), default=0), MAX_COLUMNAS)
    cortadas = [[_escribir(v) for v in f[:ancho]] for f in filas[:MAX_FILAS]]
    while cortadas and not any(cortadas[-1]):
        cortadas.pop()
    return {"nombre": nombre, "filas": cortadas, "faltan": max(len(filas) - MAX_FILAS, 0)}


def original(nombre: str, contenido: bytes) -> list[dict]:
    """El archivo como una o más tablas; si no se puede mostrar, queda descargarlo."""
    try:
        if contenido[:5] == b"%PDF-":
            return [_tabla(nombre, [[ln] for ln in _texto_pdf(contenido).splitlines() if ln.strip()])]
        if contenido[:4] == b"PK\x03\x04" and nombre.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(contenido)) as z:
                archivos = [i for i in z.infolist() if not i.is_dir()]
                if sum(i.file_size for i in archivos) > MAX_DESCOMPRIMIDO:
                    return []
                return [t for i in archivos for t in original(i.filename.rsplit("/", 1)[-1], z.read(i))]
        if not contenido.strip():
            return [_tabla(nombre, [])]
        return [_tabla(n, f) for n, f in _hojas(nombre, contenido).items()]
    except Exception:
        return []


def ver(liq: dict, clase: str, guardado: tuple[str, bytes] | None) -> dict:
    cargado = next(a for a in liq["archivos"] if a["clase"] == clase)
    return {
        "titulo": CLASES[clase], "nombre": cargado["nombre"], "leido": leido(liq, clase),
        "original": original(*guardado) if guardado else None,
        "avisos": [a["texto"] for a in liq["avisos"] if a["archivo"] == cargado["nombre"]],
    }
