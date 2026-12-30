"""Asiento de provisión de IIBB: una hoja por mes con un bloque por cliente, como el Excel del estudio.

Se eligen clientes de los cargados en Clientes. De Xubio se baja el Libro IVA Ventas del mes de cada
uno. La base imponible es el neto gravado al 21, 10,5 y 27 % más lo no gravado o exento, sin el IVA ni las
percepciones. Lo vendido en las provincias de la ficha del cliente se reparte entre ellas con su coeficiente; lo vendido
en las demás, y lo que no tiene provincia, se suma entero a la que más vendió. Lo bajado se guarda en
datos/provision/AAAA-MM.json para no tener que bajarlo de nuevo.
"""

from __future__ import annotations

from datetime import datetime

from openpyxl import Workbook

from . import almacen, calculo, vistas
from .borrador import Hoja, escribir, guardar, pintar
from .calculo import JURISDICCIONES

_NOMBRES = {901: "CABA", 902: "BUENOS AIRES", 923: "T.DEL FUEGO A.I.A.S.", 922: "SGO. DEL ESTERO"}


# Las columnas del Libro IVA Ventas que toma la provisión.
ALICUOTAS = ("21", "10.5", "27")
# Más que esto en una provincia donde el cliente no está dado de alta: hay que hablar con él para darlo de alta.
TOPE_SIN_ALTA = 15_000_000


def importes(ventas: list[dict]) -> dict:
    """Lo que se toma de las ventas: el neto por alícuota, lo no gravado o exento, la base y el IVA. «fuera» es el neto de otras alícuotas."""
    def suma(valores) -> float:
        return round(sum(valores), 2)
    neto = {a: suma(v["neto"].get(a, 0) for v in ventas) for a in ALICUOTAS}
    exento = suma(v["no_gravado"] for v in ventas)
    return {"neto": neto, "exento": exento, "base": suma([*neto.values(), exento]),
            "iva": suma(v["iva"].get(a, 0) for v in ventas for a in ALICUOTAS),
            "fuera": suma(n for v in ventas for a, n in v["neto"].items() if a not in ALICUOTAS)}


def _rotulo(codigo: int) -> str:
    return f"{codigo}-{_NOMBRES.get(codigo, JURISDICCIONES.get(codigo, '').upper())}"


def _archivo(periodo: str):
    return almacen.DATOS / "provision" / f"{periodo}.json"


def bajados(periodo: str) -> dict:
    """Por cliente: las ventas del mes que se bajaron de Xubio, o el error de la última vez."""
    return almacen._leer(_archivo(periodo), {})


def anotar(periodo: str, cliente_id: str, **datos) -> None:
    with almacen.candado:
        todos = bajados(periodo)
        todos[cliente_id] = {**todos.get(cliente_id, {}), **datos, "cuando": datetime.now().isoformat(timespec="seconds")}
        almacen._escribir(_archivo(periodo), todos)


# Las cuentas del asiento que se recomiendan: las del Excel del estudio.
RECOMENDADAS = {"debe": {"nombre": "Ingresos Brutos", "codigo": "4.1.3.14"},
                "haber": {"nombre": "Provisión Ingresos Brutos", "codigo": "2.1.3.17"}}


def _archivo_cuentas():
    return almacen.DATOS / "provision" / "cuentas.json"


def _plano(texto: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)).lower().strip()


def recomendada(lista: list[dict], lado: str) -> dict | None:
    """La cuenta recomendada para ese lado entre las de Xubio: por nombre exacto, o si no, por código."""
    rec = RECOMENDADAS[lado]
    return next((c for c in lista if _plano(c["nombre"]) == _plano(rec["nombre"])), None) \
        or next((c for c in lista if c["codigo"] == rec["codigo"]), None)


def cuentas(cliente_id: str) -> dict:
    """Las cuentas del asiento de un cliente: las de su empresa en Xubio, las elegidas y las recomendadas.

    Sin elegir, va la recomendada. Sin traer las de Xubio, van las recomendadas tal cual.
    """
    dato = almacen._leer(_archivo_cuentas(), {}).get(cliente_id, {})
    lista = dato.get("lista", [])
    salida = {"lista": lista, "traidas": dato.get("traidas", ""), "error": dato.get("error", "")}
    for lado in ("debe", "haber"):
        rec = recomendada(lista, lado) if lista else RECOMENDADAS[lado]
        elegida = next((c for c in lista if c["codigo"] == dato.get(lado)), None) if lista else None
        salida[f"{lado}_recomendada"] = rec
        salida[lado] = elegida or rec
    return salida


def guardar_cuentas(cliente_id: str, lista: list[dict] | None = None, error: str = "", **elegidas: str) -> dict:
    """Guarda las cuentas traídas de Xubio y/o las elegidas (por código) de un cliente."""
    with almacen.candado:
        todos = almacen._leer(_archivo_cuentas(), {})
        dato = todos.get(cliente_id, {})
        if lista is not None:
            dato.update(lista=lista, traidas=datetime.now().isoformat(timespec="seconds"), error="")
        if error:
            dato["error"] = error
        for lado, codigo in elegidas.items():
            if lado not in ("debe", "haber"):
                raise ValueError("Solo hay cuenta del debe y del haber.")
            if not any(c["codigo"] == codigo for c in dato.get("lista", [])):
                raise ValueError("Esa cuenta no está en el plan de cuentas que se trajo de Xubio.")
            dato[lado] = codigo
        todos[cliente_id] = dato
        almacen._escribir(_archivo_cuentas(), todos)
    return cuentas(cliente_id)


def _avisos_otras(iibb: dict) -> tuple[list[str], list[str]]:
    """Lo vendido donde el cliente no está dado de alta: (lo que hay que hablar con el cliente, lo que se sumó)."""
    otras = iibb["otras"]
    if not otras:
        return [], []
    a_cual = JURISDICCIONES[iibb["mayor"]]
    sin = {n for n in otras if calculo._plano(n) in ("", "sin provincia")}
    altas = [f"Hablar con el cliente: vendió {calculo.pesos(v)} en {n} (más de 15 millones) y ahí no está dado de alta. Hay que darlo de alta. Por ahora se sumó a {a_cual}."
             for n, v in otras.items() if n not in sin and v > TOPE_SIN_ALTA]
    detalle = "; ".join(f"{'Sin provincia' if n in sin else n} {calculo.pesos(v)}" for n, v in sorted(otras.items(), key=lambda x: -x[1]))
    avisos = [f"Se sumaron {calculo.pesos(iibb['sumado'])} a {a_cual}, la que más vendió, de provincias sin alta: {detalle}."]
    if sin:
        avisos.append(f"Hay {calculo.pesos(sum(otras[n] for n in sin))} en ventas sin provincia: completala en Xubio.")
    return altas, avisos


def bloque(cliente: dict, periodo: str) -> dict:
    """El bloque de un cliente: lo que hay de él en el mes y, si están las ventas, la provisión."""
    dato = bajados(periodo).get(cliente["id"], {})
    salida = {"id": cliente["id"], "cliente": cliente["nombre"], "cuit": cliente["cuit"], "listo": False,
              "bajado": dato.get("cuando", "") if "ventas" in dato else "", "error": dato.get("error", ""),
              "cantidad": 0, "base": 0.0, "iva": 0.0, "anticipo": 0.0, "filas": [], "avisos": [], "altas": [],
              "cuentas": cuentas(cliente["id"]), "asiento": dato.get("asiento", "")}
    if "ventas" not in dato:
        return salida
    liq = almacen.nueva(f"provision_{cliente['id']}_{periodo}", cliente, periodo)
    mono = calculo.es_monotributista(liq)
    # El monotributista no discrimina IVA: su base es lo facturado. En los demás, cada venta suma su neto y lo exento.
    liq["comprobantes"]["ventas"] = dato["ventas"] if mono else [{**v, "neto": {"21": importes([v])["base"]}} for v in dato["ventas"]]
    liq["juntar_otras"] = True
    if dato.get("provincias") is not None:
        liq["comprobantes"]["provincias"] = dato["provincias"]
        liq["archivos"] = [{"clase": "ventas_provincia"}]
    if "ventas_provincia" in calculo.faltantes(liq):
        # Sin las provincias, la jurisdicción nueva daría cero y las demás se llevarían sus ventas.
        nuevas = ", ".join(JURISDICCIONES[c] for c in calculo.nuevas(liq))
        return {**salida, "bajado": "", "error": f"{nuevas} es una jurisdicción nueva: falta Ventas por Provincia. Bajá de nuevo las ventas de Xubio."}
    r = calculo.calcular(liq)
    filas = [{"codigo": f["codigo"], "coeficiente": float(f["coeficiente"]), "alicuota": float(f["alicuota"]), "nueva": f["nueva"],
              "ajuste_base": float(f["ajuste_base"]), "base": float(f["neto"]), "adicional": float(f["adicional"]), "anticipo": float(f["impuesto"] + f["adicional"]),
              "sumado": float(r["iibb"]["sumado"]) if f["codigo"] == r["iibb"]["mayor"] else 0.0}
             for f in r["iibb"]["filas"]]
    altas, avisos_otras = _avisos_otras(r["iibb"])
    if len(liq["jurisdicciones"]) > 1 and dato["ventas"] and not calculo.hay_provincias(liq):
        altas.append("No se revisó si vendió en provincias donde no está dado de alta: todo se repartió por coeficiente. "
                     + (dato.get("sin_provincias") or "Bajá de nuevo las ventas de Xubio."))
    avisos = list(r["iibb"]["avisos_impuesto"]) + avisos_otras
    if any(int(j["codigo"]) == calculo.CHACO and j.get("variables") is None for j in liq["jurisdicciones"]):
        avisos.append("Falta decir en Clientes qué 10 % se aplica en Chaco: todavía no se sumó ni se restó.")
    suma = round(sum(f["coeficiente"] for f in filas), 6)
    if not filas:
        avisos.append("El cliente no tiene jurisdicciones: cargalas en Clientes.")
    elif abs(suma - 1) > 0.00005 and not r["iibb"]["reparto_ok"]:
        avisos.append(f"Los coeficientes del cliente suman {suma:g} y tienen que sumar 1: corregilos en Clientes.")
    suyo = importes(dato["ventas"])
    if suyo["fuera"] and not mono:
        avisos.append(f"Hay {calculo.pesos(suyo['fuera'])} de neto al 2,5 o al 5 % que no se toman: la provisión usa el 21, el 10,5, el 27 y lo exento.")
    if not dato["ventas"]:
        avisos.append("Xubio no tiene ventas de este mes.")
    return {**salida, "listo": True, "cantidad": len(dato["ventas"]), "base": float(r["base"]), "iva": suyo["iva"],
            "anticipo": round(sum(f["anticipo"] for f in filas), 2), "filas": filas, "avisos": avisos, "altas": altas}


def _original(periodo: str, cliente_id: str):
    return almacen.DATOS / "provision" / "archivos" / f"{periodo}_{cliente_id}.bin"


def guardar_original(periodo: str, cliente_id: str, datos: bytes) -> None:
    """El Excel tal como lo bajó el bot de Xubio, para mostrarlo en la vista previa."""
    ruta = _original(periodo, cliente_id)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)


def traido(periodo: str, cliente_id: str) -> dict:
    """Lo que se bajó de Xubio para un cliente: el Libro IVA Ventas del mes, comprobante por comprobante."""
    dato = bajados(periodo).get(cliente_id)
    if not dato or "ventas" not in dato:
        raise KeyError("Todavía no se bajaron las ventas de ese cliente.")
    ventas = [{"fecha": v["fecha"], "tipo": v["tipo"], "numero": v["numero"], "nombre": v["nombre"], "cuit": v["cuit"],
               "neto": round(sum(v["neto"].values()), 2), "iva": round(sum(v["iva"].values()), 2),
               "otros": round(v["no_gravado"] + v["internos"] + v["percepcion_iibb"] + v["percepcion_iva"] + v["retencion_iva"], 2),
               "total": v["total"]} for v in dato["ventas"]]
    suma = {k: round(sum(v[k] for v in ventas), 2) for k in ("neto", "iva", "otros", "total")}
    ruta = _original(periodo, cliente_id)
    hojas = vistas.original(dato.get("archivo", ""), ruta.read_bytes()) if ruta.exists() else []
    return {"archivo": dato.get("archivo", ""), "cuando": dato["cuando"], "ventas": ventas, "totales": suma, "importes": importes(dato["ventas"]), "hojas": hojas,
            "mono": calculo.es_monotributista({"categoria": almacen.cliente(cliente_id).get("categoria")})}


def bloques(periodo: str, ids: list[str] | None = None) -> list[dict]:
    """Los clientes cargados (o los de `ids`), con lo que haya de cada uno en el mes."""
    clientes = [c for c in almacen.clientes() if ids is None or c["id"] in ids]
    return [bloque(c, periodo) for c in clientes]


def hoja(periodo: str, clientes: list[dict]) -> Hoja:
    """La hoja «MMAAAA» del archivo, como la del estudio: por cliente, título, encabezado, una fila por
    jurisdicción y el total, con dos filas libres entre bloques. Mismas fórmulas y formatos."""
    h = Hoja(f"{periodo[5:]}{periodo[:4]}", [23, 21.71, 13, 16.71, 9.14, 22.86])
    h.grilla = False
    fila = 1
    for c in clientes:
        h.poner(f"A{fila}", c["cliente"], "ptitulo", hasta=f"F{fila}")
        for i, texto in enumerate(("Juridiccion", "Total Base Imponible", "COEFICIENTE", "Base Imponible", "Alicuota", "Anticipo del Impuesto Determinado")):
            h.poner(f"{'ABCDEF'[i]}{fila + 1}", texto, "pcab")
        primera = fila + 2
        for r, f in enumerate(c["filas"], start=primera):
            h.poner(f"A{r}", _rotulo(f["codigo"]))
            if r == primera:
                h.poner(f"B{r}", c["base"], formato="pbase")
            h.poner(f"C{r}", f["coeficiente"], formato="pcoef")
            # Lo de las provincias sin alta va a la vista en la fórmula de la que más vendió.
            ajuste = "".join(f"{x:+.2f}" for x in (f["ajuste_base"], f["sumado"]) if x)
            # Ni las ventas de una jurisdicción nueva, que van enteras a su fila, ni las de provincias sin alta se reparten.
            aparte = [x["base"] - x["ajuste_base"] - x["sumado"] for x in c["filas"] if x["nueva"]] + [x["sumado"] for x in c["filas"]]
            nuevas = "".join(f"{-x:+.2f}" for x in aparte if x)
            general = f"($B${primera}{nuevas})" if nuevas else f"$B${primera}"
            h.poner(f"D{r}", f["base"] if f["nueva"] else f"=+{general}*C{r}{ajuste}", formato="pesos")
            h.poner(f"E{r}", round(f["alicuota"] / 100, 6), formato="palic")
            h.poner(f"F{r}", f"=+D{r}*E{r}" + (f"{f['adicional']:+.2f}" if f["adicional"] else ""), formato="pesos")
        total = primera + max(len(c["filas"]), 1)
        h.poner(f"A{total}", "Total", "ptotalc", "pcont")
        h.poner(f"B{total}", None, "ptotalc", "pcont")
        h.poner(f"C{total}", f"=SUM(C{primera}:C{total - 1})", "ptotal", "pcant")
        h.poner(f"D{total}", f"=SUM(D{primera}:D{total - 1})", "ptotal", "pesos")
        h.poner(f"E{total}", None, "ptotal", "pesos")
        h.poner(f"F{total}", f"=SUM(F{primera}:F{total - 1})", "ptotal", "pesos")
        fila = total + 3
    if not clientes:
        h.poner("A1", f"Elegí clientes y bajá sus ventas de {periodo[5:]}/{periodo[:4]} de Xubio.")
    return h


def elegidos(periodo: str, ids: list[str] | None) -> list[dict]:
    """Los bloques que van a la hoja: los elegidos que ya tienen las ventas."""
    return [b for b in bloques(periodo, ids) if b["listo"]]


def vista(periodo: str, ids: list[str] | None = None) -> dict:
    return {"periodo": periodo, "clientes": bloques(periodo), "hoja": pintar([hoja(periodo, elegidos(periodo, ids))], 1)[0]}


def excel(periodo: str, ids: list[str] | None = None) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    escribir(wb, hoja(periodo, elegidos(periodo, ids)), logo=False)
    return guardar(wb)
