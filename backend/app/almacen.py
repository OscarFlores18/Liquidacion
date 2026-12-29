"""Clientes y liquidaciones en archivos JSON, dentro de `backend/datos/`.

Una liquidación es un cliente y un mes: su id es «<cliente>_<AAAA-MM>».
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from datetime import date, datetime
from pathlib import Path

from . import calculo, lectores
from .periodos import mes_anterior

DATOS = Path(os.environ.get("LIQUIDACION_DATOS") or Path(__file__).resolve().parents[1] / "datos")
# Los bots escriben desde otro hilo: leer, cambiar y guardar va siempre con el candado.
candado = threading.RLock()


class NoExiste(KeyError):
    pass


def _leer(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return defecto


def _escribir(ruta: Path, datos) -> None:
    """Primero a un temporal: si se corta la luz, queda el archivo anterior entero."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    temporal.replace(ruta)


# --- Clientes ------------------------------------------------------------------------


def clientes() -> list[dict]:
    return sorted(_leer(DATOS / "clientes.json", []), key=lambda c: c["nombre"].casefold())


def cliente(id_: str) -> dict:
    encontrado = next((c for c in clientes() if c["id"] == id_), None)
    if not encontrado:
        raise NoExiste("El cliente no existe.")
    return encontrado


def guardar_cliente(datos: dict, id_: str | None = None) -> dict:
    with candado:
        lista = clientes()
        if any(c["cuit"] == datos["cuit"] and c["id"] != id_ for c in lista):
            raise ValueError("Ya hay un cliente con ese CUIT.")
        if id_ and not any(c["id"] == id_ for c in lista):
            raise NoExiste("El cliente no existe.")
        nuevo = {**datos, "id": id_ or uuid.uuid4().hex[:10]}
        _escribir(DATOS / "clientes.json", [c for c in lista if c["id"] != nuevo["id"]] + [nuevo])
        return nuevo


def borrar_cliente(id_: str) -> None:
    with candado:
        cliente(id_)
        if any(r["cliente_id"] == id_ for r in liquidaciones()):
            raise ValueError("El cliente tiene liquidaciones: borralas primero.")
        suyas = [p for p in proyecciones() if p["cliente_id"] == id_]
        if any(p["archivos"] for p in suyas):
            raise ValueError("El cliente tiene proyecciones de IVA: borralas primero, en Liquidaciones.")
        for p in suyas:  # se abrieron, pero nunca se trajo nada
            borrar_liquidacion(p["id"])
        _escribir(DATOS / "clientes.json", [c for c in clientes() if c["id"] != id_])


# --- Liquidaciones ---------------------------------------------------------------------


def _ruta(id_: str) -> Path:
    m = re.fullmatch(r"(proy_)?[0-9a-f]{10}_\d{4}-\d{2}", id_)
    if not m:
        raise NoExiste("La liquidación no existe.")
    # Las proyecciones se guardan igual que una liquidación, pero aparte: no son el mes liquidado.
    return DATOS / ("proyecciones" if m[1] else "liquidaciones") / f"{id_}.json"


def liquidacion(id_: str) -> dict:
    datos = _leer(_ruta(id_), None)
    if datos is None:
        raise NoExiste("La liquidación no existe.")
    if "sirtac" not in datos:
        # Las de antes de la opción: lo que diga la ficha del cliente.
        datos["sirtac"] = bool(next((c.get("sirtac") for c in clientes() if c["id"] == datos.get("cliente_id")), False))
    return datos


def guardar_liquidacion(liq: dict) -> dict:
    liq["modificada"] = datetime.now().isoformat(timespec="seconds")
    _escribir(_ruta(liq["id"]), liq)
    _limpiar_originales(liq)
    return liq


def borrar_liquidacion(id_: str) -> None:
    with candado:
        liquidacion(id_)
        _ruta(id_).unlink()
        shutil.rmtree(_carpeta_originales(id_), ignore_errors=True)


def saldos_del_mes_anterior(cliente_id: str, periodo: str) -> dict | None:
    """Con qué saldos a favor cerró el mes anterior, si se liquidó acá, y si ese mes está completo."""
    try:
        previa = liquidacion(f"{cliente_id}_{mes_anterior(periodo)}")
    except NoExiste:
        return None
    r = calculo.calcular(previa)
    return {
        "iibb": {str(f["codigo"]): float(f["a_favor"]) for f in r["iibb"]["filas"]},
        "saldo_tecnico": float(r["iva"]["saldo_tecnico"]), "saldo_libre": float(r["iva"]["saldo_libre"]),
        "completo": not {"ventas", "compras", "arca"} & set(r["faltan"]),
    }


def nueva(id_: str, cliente_: dict, periodo: str, previos: dict | None = None) -> dict:
    """Una liquidación vacía, sin guardar."""
    previos = previos or {"iibb": {}, "saldo_tecnico": 0.0, "saldo_libre": 0.0}
    return {
        "id": id_, "cliente_id": cliente_.get("id", ""), "cliente": cliente_["nombre"], "cuit": cliente_["cuit"],
        "categoria": cliente_.get("categoria", "ri"), "sirtac": bool(cliente_.get("sirtac")), "periodo": periodo, "vencimiento": None,
        "jurisdicciones": [{**j, "ajuste_base": 0.0, "saldo_anterior": previos["iibb"].get(str(j["codigo"]), 0.0)}
                           for j in cliente_["jurisdicciones"]],
        "transporte": {"base": 0.0, "alicuota": 2.0},
        "iva": {"ajuste_cf": 0.0, "saldo_tecnico": previos["saldo_tecnico"],
                "saldo_libre": previos["saldo_libre"], "compensaciones": 0.0},
        "comprobantes": {"ventas": [], "compras": []}, "movimientos": [], "archivos": [], "avisos": [],
        "creada": datetime.now().isoformat(timespec="seconds"),
    }


def crear_liquidacion(cliente_id: str, periodo: str) -> dict:
    """Arranca con los coeficientes del cliente y los saldos con que cerró el mes anterior."""
    with candado:
        datos = cliente(cliente_id)
        id_ = f"{cliente_id}_{periodo}"
        if _ruta(id_).exists():
            raise ValueError("Ese mes ya está creado para el cliente.")
        return guardar_liquidacion(nueva(id_, datos, periodo, saldos_del_mes_anterior(cliente_id, periodo)))


def rearmar_liquidacion(id_: str) -> dict:
    """La hace de nuevo con lo que hoy dice la ficha del cliente. Quedan los archivos y el vencimiento; se van los ajustes a mano.

    El saldo a favor anterior sale de la DDJJ de SIFERE; si no se consultó, del mes anterior; si tampoco está, queda el que había.
    """
    with candado:
        liq = liquidacion(id_)
        ficha = cliente(liq["cliente_id"])
        if not ficha["jurisdicciones"]:
            raise ValueError("El cliente no tiene jurisdicciones: cargalas en Clientes antes de rearmar.")
        previos = saldos_del_mes_anterior(liq["cliente_id"], liq["periodo"])
        limpia = nueva(id_, ficha, liq["periodo"], previos)
        declarado = (liq.get("sifere") or {}).get("anterior", {})
        habia = {str(j["codigo"]): float(j.get("saldo_anterior") or 0) for j in liq["jurisdicciones"]}
        for j in limpia["jurisdicciones"]:
            codigo = str(j["codigo"])
            j["saldo_anterior"] = next((s[codigo] for s in (declarado, (previos or {}).get("iibb", {}), habia) if codigo in s), 0.0)
        if not previos:
            limpia["iva"].update({k: liq["iva"][k] for k in ("saldo_tecnico", "saldo_libre")})
        for campo in ("cliente", "categoria", "sirtac", "jurisdicciones", "transporte", "iva"):
            liq[campo] = limpia[campo]
        return guardar_liquidacion(liq)


def proyecciones() -> list[dict]:
    return [p for ruta in (DATOS / "proyecciones").glob("*.json") if (p := _leer(ruta, None))]


def liquidaciones() -> list[dict]:
    """Resumen de todas, de la más nueva a la más vieja."""
    salida = []
    for ruta in (DATOS / "liquidaciones").glob("*.json"):
        liq = _leer(ruta, None)
        if not liq:
            continue
        r = calculo.calcular(liq)
        # Sin todos los archivos los controles no dicen nada: lo que importa es qué falta.
        problemas = [{"nivel": "error", "titulo": f"Falta cargar {calculo.TITULOS[c]}"} for c in r["faltan"]] \
            or [{k: c[k] for k in ("nivel", "titulo")} for c in r["controles"] if c["nivel"] != "ok"]
        salida.append({
            **{k: liq[k] for k in ("id", "cliente_id", "cliente", "cuit", "periodo", "vencimiento", "modificada")},
            "base": r["base"], "iibb_a_pagar": r["iibb"]["total"]["a_pagar"],
            "iibb_a_favor": r["iibb"]["total"]["a_favor"], "iva_a_pagar": r["iva"]["a_pagar"],
            "iva_a_favor": r["iva"]["saldo_tecnico"] + r["iva"]["saldo_libre"],
            # Vienen primero los errores: el primero da el color.
            "estado": problemas[0]["nivel"] if problemas else "ok", "problemas": problemas,
            "faltan": len(r["faltan"]),
        })
    return sorted(salida, key=lambda x: (x["periodo"], x["modificada"]), reverse=True)


def _carpeta_originales(id_: str) -> Path:
    return DATOS / "originales" / _ruta(id_).stem


def guardar_original(liq: dict, nombre: str, contenido: bytes) -> str:
    """Guarda el archivo como vino, para poder mirarlo después. Devuelve su nombre en el disco."""
    limpio = "".join(c for c in Path(nombre).name if c.isalnum() or c in "._- ").strip()[-120:]
    interno = f"{uuid.uuid4().hex[:8]}_{limpio}"
    carpeta = _carpeta_originales(liq["id"])
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / interno).write_bytes(contenido)
    return interno


def original(liq: dict, clase: str) -> tuple[str, bytes] | None:
    """(nombre, contenido) del archivo con el que se cargó esa clase, si se guardó."""
    interno = next((a.get("original") for a in liq["archivos"] if a["clase"] == clase), None)
    ruta = _carpeta_originales(liq["id"]) / interno if interno else None
    return (interno.split("_", 1)[1], ruta.read_bytes()) if ruta and ruta.is_file() else None


def _limpiar_originales(liq: dict) -> None:
    """Borra las copias que ya no corresponden a nada cargado."""
    en_uso = {a.get("original") for a in liq["archivos"]}
    for ruta in _carpeta_originales(liq["id"]).glob("*"):
        if ruta.name not in en_uso:
            ruta.unlink(missing_ok=True)


def incorporar(liq: dict, nombre: str, lectura, original: str | None = None) -> dict:
    """Suma lo leído de un archivo. Cada clase reemplaza a la misma clase anterior."""
    for libro in ("ventas", "compras"):
        if libro in lectura.clases:
            liq["comprobantes"][libro] = getattr(lectura, libro)
    if "ventas_provincia" in lectura.clases:
        liq["comprobantes"]["provincias"] = lectura.provincias
    # SIRCAR viene de a una provincia: las que este archivo no trae se dejan.
    quedan = lambda m: m["clase"] in lectores.SIRCAR and lectura.sircar and m["impuesto"] not in lectura.sircar  # noqa: E731
    liq["movimientos"] = [m for m in liq["movimientos"] if m["clase"] not in lectura.clases or quedan(m)] + lectura.movimientos
    ahora = datetime.now().isoformat(timespec="seconds")
    liq["archivos"] = [a for a in liq["archivos"] if a["clase"] not in lectura.clases]
    for clase in sorted(lectura.clases):
        cantidad = len(getattr(lectura, clase)) if clase in ("ventas", "compras") else len(lectura.provincias) if clase == "ventas_provincia" \
            else sum(m["clase"] == clase for m in liq["movimientos"])
        liq["archivos"].append({"clase": clase, "nombre": nombre, "cantidad": cantidad, "cargado": ahora, "original": original})
    liq["avisos"] = [a for a in liq["avisos"] if a["archivo"] != nombre] + [
        {"archivo": nombre, "texto": t, **({"dato": lectura.sin_impuesto[t]} if t in lectura.sin_impuesto else {})} for t in lectura.avisos]
    return liq


def con_detalle(liq: dict) -> dict:
    """La liquidación con todas las columnas de cada descarga, para armar las hojas. No se guarda.

    Las que se cargaron antes de que se guardaran esas columnas se completan con el archivo original.
    """
    movimientos = liq["movimientos"]
    firma = lambda ms: sorted((m["cuit"], m["fecha"], m["impuesto"] == "IVA", str(m["impuesto"]), m["tipo"], m["importe"]) for m in ms)  # noqa: E731
    for clase in {m["clase"] for m in movimientos if "datos" not in m}:
        guardado = original(liq, clase)
        if not guardado:
            continue
        try:
            completos = [m for m in lectores.leer(*guardado).movimientos if m["clase"] == clase]
        except ValueError:
            continue
        # Solo si es exactamente lo mismo: el Excel no puede decir otra cosa que la página.
        if firma(completos) == firma(m for m in movimientos if m["clase"] == clase):
            movimientos = [m for m in movimientos if m["clase"] != clase] + completos
    return {**liq, "movimientos": movimientos}


def quitar(liq: dict, clase: str) -> dict:
    if clase in ("ventas", "compras"):
        liq["comprobantes"][clase] = []
    if clase == "ventas_provincia":
        liq["comprobantes"].pop("provincias", None)
    liq["movimientos"] = [m for m in liq["movimientos"] if m["clase"] != clase]
    liq["archivos"] = [a for a in liq["archivos"] if a["clase"] != clase]
    nombres = {a["nombre"] for a in liq["archivos"]}
    liq["avisos"] = [a for a in liq["avisos"] if a["archivo"] in nombres]
    return liq


def aplicar_ddjj(liq: dict, ddjj: dict[int, dict[str, float]]) -> tuple[list[str], list[str]]:
    """Toma el saldo a favor de la última DDJJ de SIFERE. Devuelve lo que cargó y lo que no pudo."""
    anterior, este = mes_anterior(liq["periodo"]).replace("-", ""), liq["periodo"].replace("-", "")
    hecho, problemas = [], []
    sifere = liq.setdefault("sifere", {"anterior": {}, "presentado": {}})
    sifere["consultado"] = datetime.now().isoformat(timespec="seconds")
    for j in liq["jurisdicciones"]:
        codigo = int(j["codigo"])
        if codigo not in ddjj:
            continue
        nombre, meses = calculo.nombre_jurisdiccion(codigo), ddjj[codigo]
        sifere["presentado"].pop(str(codigo), None)
        sifere["anterior"].pop(str(codigo), None)
        if este in meses:
            sifere["presentado"][str(codigo)] = meses[este]
        if anterior not in meses:
            problemas.append(f"En SIFERE no figura la declaración de {anterior[4:]}/{anterior[:4]} de {nombre}: el saldo anterior quedó como estaba.")
            continue
        saldo, antes = max(meses[anterior], 0.0), float(j.get("saldo_anterior") or 0)
        sifere["anterior"][str(codigo)] = saldo
        j["saldo_anterior"] = saldo
        hecho.append(f"saldo a favor de {nombre} {calculo.pesos(calculo.dec(saldo))}"
                     + (f" (decía {calculo.pesos(calculo.dec(antes))})" if abs(antes - saldo) > 0.005 else ""))
    return hecho, problemas


def aplicar_saldos_iva(liq: dict, tecnico: float, libre: float) -> list[str]:
    """Guarda los saldos de IVA que dice Xubio. Pasan a la cuenta solo si no hay otros mejores:
    ni los del mes anterior liquidado acá ni unos escritos a mano. Si no, la proyección los ofrece."""
    antes, iva = liq.get("iva_xubio") or {"saldo_tecnico": 0.0, "saldo_libre": 0.0}, liq["iva"]
    nuevos = {"saldo_tecnico": tecnico, "saldo_libre": libre}
    liq["iva_xubio"] = {**nuevos, "consultado": datetime.now().isoformat(timespec="seconds")}
    if liq["id"].startswith("proy_"):
        if liq.get("saldos_a_mano"):
            return ["saldos de IVA del mes anterior (quedaron los que elegiste)"]
        # Xubio puede arrastrar un saldo viejo: si el mes anterior está liquidado acá, los de Xubio son para comparar.
        iva.update(nuevos)
        if (saldos_del_mes_anterior(liq["cliente_id"], liq["periodo"]) or {}).get("completo"):
            return ["saldos de IVA del mes anterior (quedaron los de tu liquidación)"]
        return [f"saldos de IVA del mes anterior: técnico {calculo.pesos(calculo.dec(tecnico))} y libre disponibilidad {calculo.pesos(calculo.dec(libre))}"]
    a_mano = any(abs(float(iva.get(k) or 0) - antes[k]) > 0.005 for k in nuevos)
    if a_mano or saldos_del_mes_anterior(liq["cliente_id"], liq["periodo"]):
        return ["saldos de IVA del mes anterior (para comparar en la proyección)"]
    iva.update(nuevos)
    return [f"saldos de IVA del mes anterior: técnico {calculo.pesos(calculo.dec(tecnico))} y libre disponibilidad {calculo.pesos(calculo.dec(libre))}"]


def aplicar_iva_arca(liq: dict, datos: dict) -> list[str]:
    """Guarda el saldo de IVA de la declaración presentada y lo que se compensó. Lo usa la proyección."""
    liq["iva_arca"] = {**datos, "consultado": datetime.now().isoformat(timespec="seconds")}
    queda = datos["libre"] if datos["disponible"] is None else datos["disponible"]
    return [f"saldo de IVA de la declaración presentada: técnico {calculo.pesos(calculo.dec(datos['tecnico']))} y libre disponibilidad {calculo.pesos(calculo.dec(queda))}"
            + (f" (se le restó {calculo.pesos(calculo.dec(datos['compensado']))})" if datos["compensado"] else "")]


def faltan_del_padron(jurisdicciones: list[dict], padron: dict[int, tuple[str | None, str | None]], periodo: str) -> tuple[list[dict], list[dict]]:
    """(nuevas, otras) que figuran en el Padrón Web y no están cargadas. `padron`: {921: (alta, cese)}.

    Nuevas son las que todavía no pasaron por una declaración anual: no tienen coeficiente.
    """
    anio, mes = map(int, periodo.split("-"))
    sin_anual = f"{anio - (mes < 4)}-01-01"  # el CM05 de un año se usa desde abril del siguiente
    propias = {int(j["codigo"]) for j in jurisdicciones}
    nuevas, otras = [], []
    for codigo, (alta, cese) in sorted(padron.items()):
        if codigo in propias or codigo not in calculo.JURISDICCIONES or not alta or alta[:7] > periodo or cese and cese[:7] < periodo:
            continue
        (otras if alta < sin_anual else nuevas).append({"codigo": codigo, "nombre": calculo.nombre_jurisdiccion(codigo), "alta": alta})
    return nuevas, otras


def aplicar_padron(liq: dict, padron: dict[int, tuple[str | None, str | None]]) -> tuple[list[str], list[str]]:
    """Agrega las nuevas a la liquidación y a la ficha del cliente, para los meses que siguen. De las otras
    solo se avisa: el coeficiente lo tiene que cargar la persona."""
    for j in liq["jurisdicciones"]:
        alta = padron.get(int(j["codigo"]), (None, None))[0]
        if j.get("nueva") and alta and not j.get("alta"):
            j["alta"] = alta[:7]
    dia = lambda iso: f"{iso[8:]}/{iso[5:7]}/{iso[:4]}"  # noqa: E731
    nuevas, otras = faltan_del_padron(liq["jurisdicciones"], padron, liq["periodo"])
    agregar = [{"codigo": x["codigo"], "coeficiente": 0.0, "alicuota": 0.0, "nueva": True, "alta": x["alta"][:7]} for x in nuevas]
    ficha = next((c for c in clientes() if c["id"] == liq["cliente_id"]), None)
    if ficha:
        # Si la ficha ya la tiene (con su alícuota), la liquidación toma esa.
        ya = {j["codigo"]: j for j in ficha["jurisdicciones"]}
        suyas = [j for j in agregar if j["codigo"] not in ya]
        agregar = [dict(ya.get(j["codigo"], j)) for j in agregar]
        if suyas:
            ficha = {**ficha, "jurisdicciones": sorted(ficha["jurisdicciones"] + suyas, key=lambda j: j["codigo"])}
            guardar_cliente({k: v for k, v in ficha.items() if k != "id"}, ficha["id"])
    if agregar:
        liq["jurisdicciones"] = sorted(liq["jurisdicciones"] + [{**j, "ajuste_base": 0.0, "saldo_anterior": 0.0} for j in agregar], key=lambda j: j["codigo"])
    return [f"jurisdicción nueva {x['nombre']} (alta {dia(x['alta'])})" + (": falta su alícuota" if not j.get("alicuota") else "") for x, j in zip(nuevas, agregar)], [
        f"En el padrón de SIFERE el cliente está en {x['nombre']} desde el {dia(x['alta'])} y no está en la liquidación: agregala con su coeficiente en Cálculo, Ingresos Brutos."
        for x in otras]


def aplicar_papel(liq: dict, papel: dict) -> dict:
    # Lo que se le suma o resta al impuesto: manda lo que ya estaba, que dice también sobre qué y por qué.
    antes = {int(j["codigo"]): j.get("variables") for j in liq["jurisdicciones"]}
    papel = {**papel, "jurisdicciones": [{**j, "variables": j.get("variables") if antes.get(int(j["codigo"])) is None else antes[int(j["codigo"])]} for j in papel["jurisdicciones"]]}
    for campo in ("jurisdicciones", "transporte", "iva", "vencimiento"):
        liq[campo] = papel[campo]
    return liq


def fecha_valida(texto: str | None) -> bool:
    try:
        return texto is None or bool(date.fromisoformat(texto))
    except ValueError:
        return False
