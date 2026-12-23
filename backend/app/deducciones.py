"""Carga de deducciones en SIFERE Web: los lotes de percepciones y retenciones de IIBB del mes.

Salen de lo que bajan los bots de ARBA (902) y AGIP (901) en la liquidación del mes de cada cliente,
y se escriben con el diseño de importación de SIFERE Web (Comisión Arbitral), el mismo que exporta
Xubio en Impuestos > SIFERE Web. En SIFERE se importan en «Carga de Deducciones», «Insertar
deducciones por lotes», con la jurisdicción «999-Múltiples jurisdicciones».

Percepciones, 51 caracteres por renglón:
    jurisdicción (3) · CUIT del agente con guiones (13) · fecha dd/mm/aaaa (10) · sucursal (4) ·
    constancia (8) · tipo de comprobante (1) · letra (1) · importe con coma (11)
Retenciones, 79 caracteres por renglón:
    jurisdicción (3) · CUIT (13) · fecha (10) · sucursal (4) · constancia (16) · tipo de comprobante (1) ·
    letra (1) · número de comprobante original (20) · importe con coma (11)
"""

from __future__ import annotations

import re

from . import almacen

# De dónde sale cada lote: las clases de archivo de la liquidación.
CLASES = {"percepciones": ("arba_per", "agip_per"), "retenciones": ("arba_ret", "agip_ret")}
# Qué sitio baja cada jurisdicción.
SITIOS = {901: "agip", 902: "arba"}
_TIPOS = set("FRCDO")  # Factura, Recibo, nota de Crédito, nota de Débito, Otro


def _cuit(texto: str) -> str:
    n = re.sub(r"\D", "", texto or "")
    return f"{n[:2]}-{n[2:10]}-{n[10:]}" if len(n) == 11 else ""


def _fecha(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso and len(iso) >= 10 else ""


def _importe(valor: float) -> str:
    """«00001294,40»; si es negativo, «-0000577,03» (11 lugares)."""
    texto = f"{abs(valor):.2f}".replace(".", ",")
    return ("-" + texto.rjust(10, "0")) if valor < 0 else texto.rjust(11, "0")


def comprobante(m: dict) -> dict:
    """Tipo, letra, sucursal y número del comprobante de un movimiento de ARBA o AGIP."""
    datos = m.get("datos") or {}
    tipo = str(datos.get("tipo") or datos.get("tipo comprobante") or "").strip().upper()[:1]
    letra = str(datos.get("letra") or "").strip().upper()[:1]
    numero = str(m.get("numero") or "").strip()
    sucursal, nro = "", ""
    partes = re.fullmatch(r"(\d+)-(\d+)", numero)  # ARBA: «00002-00586848»
    if partes:
        sucursal, nro = partes[1], partes[2]
    else:
        # AGIP: «A0   161100001634» (letra, sucursal y número) o solo un número («32246»).
        con_letra = re.fullmatch(r"([A-Z])\s*0?\s*(\d+)", numero)
        if con_letra:
            letra = letra or con_letra[1]
            digitos = con_letra[2]
            if len(digitos) > 12:  # «14000000840799»: sucursal 14, número de 12
                sucursal, nro = digitos[:-12], digitos[-12:]
            elif len(digitos) > 8:  # «161100001634»: sucursal 1611, número de 8
                sucursal, nro = digitos[:-8], digitos[-8:]
            else:
                nro = digitos
        else:
            nro = re.sub(r"\D", "", numero)
    if tipo not in _TIPOS:
        tipo = "O"
    if tipo == "O":
        letra = ""
    return {"tipo": tipo, "letra": letra, "sucursal": (sucursal or "0")[-4:].rjust(4, "0"), "numero": nro or "0"}


def renglon(m: dict, lote: str) -> dict:
    """Un movimiento como renglón del lote: los campos a la vista y la línea del archivo."""
    c = comprobante(m)
    fila = {"jurisdiccion": int(m["impuesto"]), "cuit": _cuit(m["cuit"]), "agente": m.get("nombre", ""), "fecha": _fecha(m["fecha"]),
            "sucursal": c["sucursal"], "tipo": c["tipo"], "letra": c["letra"], "importe": round(m["importe"], 2)}
    if lote == "percepciones":
        fila["constancia"] = c["numero"][-8:].rjust(8, "0")
        fila["original"] = ""
        linea = (f"{fila['jurisdiccion']}{fila['cuit']}{fila['fecha']}{fila['sucursal']}{fila['constancia']}"
                 f"{fila['tipo']}{fila['letra'] or ' '}{_importe(fila['importe'])}")
    else:
        fila["constancia"] = c["numero"][-16:].rjust(16, "0")
        fila["original"] = c["numero"][-20:].rjust(20, "0") if c["tipo"] != "O" else "0" * 20
        linea = (f"{fila['jurisdiccion']}{fila['cuit']}{fila['fecha']}{fila['sucursal']}{fila['constancia']}"
                 f"{fila['tipo']}{fila['letra'] or ' '}{fila['original']}{_importe(fila['importe'])}")
    fila["linea"] = linea
    return fila


def lotes(liq: dict) -> dict[str, list[dict]]:
    """Los renglones de cada lote, ordenados por jurisdicción y fecha."""
    salida = {}
    for lote, clases in CLASES.items():
        movs = [m for m in liq["movimientos"] if m["clase"] in clases and m["importe"]]
        salida[lote] = [renglon(m, lote) for m in sorted(movs, key=lambda m: (int(m["impuesto"]), m["fecha"] or "", m["cuit"]))]
    return salida


def archivo(liq: dict, lote: str) -> tuple[str, bytes]:
    """El .txt del lote, como lo pide SIFERE Web (un renglón por deducción, fin de línea de Windows)."""
    if lote not in CLASES:
        raise KeyError("Ese lote no existe.")
    filas = lotes(liq)[lote]
    if not filas:
        raise ValueError(f"No hay {lote} de ARBA ni de AGIP en el mes.")
    nombre = f"{lote.upper()}_SIFEREWEB_{liq['cuit']}_{liq['periodo'].replace('-', '')}.txt"
    return nombre, ("\r\n".join(f["linea"] for f in filas) + "\r\n").encode("ascii", "replace")


def _id(cliente_id: str, periodo: str) -> str:
    return f"{cliente_id}_{periodo}"


def cliente_del_mes(cliente: dict, periodo: str) -> dict:
    """Cómo está un cliente en el mes: su liquidación, lo cargado de ARBA y AGIP y los dos lotes."""
    jurisdicciones = [int(j["codigo"]) for j in cliente.get("jurisdicciones", [])]
    sitios = [SITIOS[j] for j in sorted(jurisdicciones) if j in SITIOS]
    salida = {"id": cliente["id"], "cliente": cliente["nombre"], "cuit": cliente["cuit"], "liquidacion": "", "sitios": sitios,
              "archivos": [], "faltan": [], "lotes": {"percepciones": [], "retenciones": []}}
    try:
        liq = almacen.liquidacion(_id(cliente["id"], periodo))
    except almacen.NoExiste:
        salida["faltan"] = [f"{c}" for s in sitios for c in (f"{s}_per", f"{s}_ret")]
        return salida
    cargadas = {a["clase"]: a for a in liq["archivos"]}
    clases = [f"{s}_{t}" for s in sitios for t in ("per", "ret")]
    return {**salida, "liquidacion": liq["id"],
            "archivos": [{"clase": c, "cantidad": cargadas[c]["cantidad"], "cargado": cargadas[c]["cargado"]} for c in clases if c in cargadas],
            "faltan": [c for c in clases if c not in cargadas], "lotes": lotes(liq)}


def vista(periodo: str) -> dict:
    return {"periodo": periodo, "clientes": [cliente_del_mes(c, periodo) for c in almacen.clientes()]}


def preparar(cliente_id: str, periodo: str) -> dict:
    """La liquidación del mes para traer lo de ARBA y AGIP: si no está, se crea como en Liquidaciones."""
    try:
        return almacen.liquidacion(_id(cliente_id, periodo))
    except almacen.NoExiste:
        return almacen.crear_liquidacion(cliente_id, periodo)
