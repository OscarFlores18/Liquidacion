"""Lee los archivos que entran en la liquidación y los deja en un formato único.

- Comprobantes de los Libros IVA de Xubio (ventas y compras).
- Movimientos: retenciones, percepciones y recaudaciones bancarias, de los
  organismos (AGIP, ARBA, ARCA, SIRCREB, SIRTAC) o contabilizadas en Xubio.
- El papel de trabajo FO 04-03 completo, del que además salen los
  coeficientes, las alícuotas y los saldos anteriores.

Cada archivo pertenece a una o más «clases» (ventas, agip_per, ...). Volver a
cargar una clase reemplaza la anterior: nunca se suma dos veces.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import warnings
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html.parser import HTMLParser

import openpyxl

from .calculo import clave_comprobante, codigo_provincia

CLASES = {
    "ventas": "Libro IVA Ventas (Xubio)",
    "compras": "Libro IVA Compras (Xubio)",
    "ventas_provincia": "Ventas por Provincia (Xubio)",
    "agip_per": "Percepciones AGIP",
    "agip_ret": "Retenciones AGIP",
    "arba_per": "Percepciones ARBA",
    "arba_ret": "Retenciones ARBA",
    "arba_banc": "Recaudaciones bancarias ARBA",
    "arba_tarj": "Recaudaciones de tarjetas ARBA",
    "arca": "Retenciones y percepciones de IVA (ARCA)",
    "arca_sire": "Retenciones de IVA por SIRE (ARCA)",
    "sircreb": "SIRCREB",
    "sirtac": "SIRTAC",
    "sircar_per": "Percepciones de otras provincias (SIRCAR)",
    "sircar_ret": "Retenciones de otras provincias (SIRCAR)",
    "xubio_retper": "Retenciones y percepciones en Xubio",
}
SIRCAR = ("sircar_per", "sircar_ret")

MAX_DESCOMPRIMIDO = 100 * 1024 * 1024


class ArchivoInvalido(ValueError):
    """El archivo no se pudo leer. El mensaje va tal cual a la pantalla."""


class NoHaceFalta(ArchivoInvalido):
    """Se reconoce, pero no aporta nada a la liquidación. Entre varios archivos, se saltea."""


@dataclass
class Lectura:
    clases: set[str] = field(default_factory=set)
    ventas: list[dict] = field(default_factory=list)
    compras: list[dict] = field(default_factory=list)
    movimientos: list[dict] = field(default_factory=list)
    # De Ventas por Provincia: a qué provincia va cada comprobante.
    provincias: list[dict] = field(default_factory=list)
    # SIRCAR se baja de a una provincia: cuáles trae, para no pisar las otras.
    sircar: set[int] = field(default_factory=set)
    # Solo del FO 04-03: cliente, cuit, jurisdicciones, iva, transporte, vencimiento, periodo.
    papel: dict | None = None
    avisos: list[str] = field(default_factory=list)
    # Los renglones de Xubio que no dicen de qué impuesto son, por el texto de su aviso.
    sin_impuesto: dict[str, dict] = field(default_factory=dict)
    # El CUIT del contribuyente, cuando el archivo lo dice (ARBA lo pone en el nombre).
    titular: str = ""

    def sumar(self, otra: "Lectura") -> None:
        self.clases |= otra.clases
        self.ventas += otra.ventas
        self.compras += otra.compras
        self.movimientos += otra.movimientos
        self.provincias += otra.provincias
        self.sircar |= otra.sircar
        self.avisos += otra.avisos
        self.sin_impuesto |= otra.sin_impuesto
        self.titular = self.titular or otra.titular
        self.papel = self.papel or otra.papel


# --- Valores sueltos ------------------------------------------------------------


def normalizar(texto) -> str:
    plano = unicodedata.normalize("NFKD", str(texto if texto is not None else ""))
    return re.sub(r"\s+", " ", "".join(c for c in plano if not unicodedata.combining(c))).strip().lower()


def numero(valor) -> float | None:
    """Importe en formato argentino o inglés; None si no es un número."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return round(float(valor), 4)
    s = re.sub(r"[$\s]", "", str(valor))
    negativo = s.startswith("-") or (s.startswith("(") and s.endswith(")"))
    s = s.strip("()-+")
    if not re.fullmatch(r"\d[\d.,]*", s):
        return None
    if "," in s and "." in s:
        miles = "." if s.rfind(",") > s.rfind(".") else ","
        s = s.replace(miles, "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return -float(s) if negativo else float(s)
    except ValueError:
        return None


def fecha(valor) -> str | None:
    """Fecha en ISO (AAAA-MM-DD) o None."""
    if isinstance(valor, (datetime, date)):
        return valor.strftime("%Y-%m-%d")
    s = str(valor or "").strip()[:10]
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%Y%m%d"):
        try:
            return datetime.strptime(s, formato).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def cuit(valor) -> str:
    """Los 11 números del CUIT, o vacío."""
    if isinstance(valor, float):
        valor = int(valor)
    # Estricto a propósito: un número de factura («A0   1234567890») también tiene 11 dígitos.
    s = str(valor or "").strip()
    return s.replace("-", "") if re.fullmatch(r"\d{2}-?\d{8}-?\d", s) else ""


# --- De archivo a hojas de filas ---------------------------------------------------


class _TablasHtml(HTMLParser):
    """ARCA y AGIP bajan como .xls un HTML con una tabla."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.filas: list[list[str]] = []
        self._celda: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.filas.append([])
        elif tag in ("td", "th") and self.filas:
            self._celda = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._celda is not None:
            self.filas[-1].append("".join(self._celda).strip())
            self._celda = None

    def handle_data(self, data):
        if self._celda is not None:
            self._celda.append(data)


def _texto(contenido: bytes) -> str:
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return contenido.decode("latin-1")


def _hojas(nombre: str, contenido: bytes) -> dict[str, list[list]]:
    if contenido[:4] == b"PK\x03\x04":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            libro = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True)
        return {h.title.strip(): [list(f) for f in h.iter_rows(values_only=True)] for h in libro.worksheets}
    if contenido[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        import xlrd

        libro = xlrd.open_workbook(file_contents=contenido)
        hojas = {}
        for h in libro.sheets():
            hojas[h.name.strip()] = [
                [xlrd.xldate_as_datetime(c.value, libro.datemode) if c.ctype == xlrd.XL_CELL_DATE else c.value
                 for c in h.row(i)] for i in range(h.nrows)]
        return hojas
    texto = _texto(contenido)
    if re.search(r"<table|<tr", texto[:20000], re.IGNORECASE):
        lector = _TablasHtml()
        lector.feed(texto)
        return {nombre: lector.filas}
    lineas = [ln for ln in texto.splitlines() if ln.strip()]
    if lineas and lineas[0].lower().startswith("sep="):
        lineas = lineas[1:]
    muestra = "\n".join(lineas[:5])
    separador = max(";\t|,", key=muestra.count)
    if not muestra.count(separador):
        return {nombre: [[ln] for ln in lineas]}
    return {nombre: [list(f) for f in csv.reader(lineas, delimiter=separador)]}


# --- Tablas con encabezado ----------------------------------------------------------


def _tablas(filas: list[list]):
    """Encuentra las tablas de una hoja, aunque haya varias una al lado de la otra.

    Devuelve (encabezados, filas) donde cada fila es {encabezado: valor}. Una tabla
    termina donde empieza otra que ocupa las mismas columnas.
    """
    abiertas: list[tuple[int, int, list[str], list[dict]]] = []
    listas: list[tuple[list[str], list[dict]]] = []
    for fila in filas:
        nuevas = []
        inicio = None
        for c, valor in enumerate(list(fila) + [None]):
            lleno = isinstance(valor, str) and valor.strip() and numero(valor) is None and not fecha(valor)
            # Las columnas «Control» no son de ninguna tabla: separan la de un lado de la del otro.
            lleno = lleno and not normalizar(valor).startswith("control")
            if lleno and inicio is None:
                inicio = c
            elif not lleno and inicio is not None:
                nombres = [normalizar(v) for v in fila[inicio:c]]
                if _firma(nombres):
                    nuevas.append((inicio, c, nombres, []))
                inicio = None
        if nuevas:
            abiertas = [a for a in abiertas if not any(a[0] < n[1] and n[0] < a[1] for n in nuevas)] + nuevas
            listas += [(n[2], n[3]) for n in nuevas]
            continue
        for desde, hasta, nombres, datos in abiertas:
            valores = list(fila[desde:hasta])
            if any(v not in (None, "") for v in valores):
                datos.append(dict(zip(nombres, valores)))
    return listas


def _firma(nombres: list[str]) -> str | None:
    """Qué tabla es, por sus encabezados."""
    n = set(nombres)
    if {"fecha", "comprobante", "neto gravado 21%", "iva 21%"} <= n:
        return "ventas" if "cliente" in n else "compras"
    if {"documento", "importe neto", "provincia"} <= n:
        return "ventas_provincia"
    # Antes que AGIP: SIRCAR también dice «Monto Percibido» y «Monto Retenido».
    if "monto sujeto" in n and ("monto percibido" in n or "monto retenido" in n):
        return "sircar_per" if "monto percibido" in n else "sircar_ret"
    if {"concepto", "modo", "importe"} <= n:
        return "xubio_retper"
    if "monto percibido" in n:
        return "agip_per"
    if "monto retenido" in n and "cuit" in n:
        return "agip_ret"
    if "importe ret./perc." in n and "impuesto" in n:
        return "arca"
    if "imprecaudporjuris" in n:
        return "agip_banc"
    for clase in ("sircreb", "sirtac"):
        if {"codigo", f"importe {clase}"} <= n:
            return clase
    if {"jurisdiccion", "monto retenido"} <= n or {"jurisdiccion", "sircreb", "sirtac"} <= n:
        return "sircreb_tabla"
    if {"cuit agente", "importe tarjetas"} <= n:
        return "arba_tarj"
    return None


def _movimiento(clase: str, tipo: str, impuesto, importe: float, *, origen="organismo", fecha_=None, cuit_="", nombre="", numero_="", datos=None) -> dict:
    return {"clase": clase, "origen": origen, "tipo": tipo, "impuesto": impuesto, "fecha": fecha_ or "",
            "cuit": cuit_, "nombre": str(nombre or "").strip(), "numero": str(numero_ or "").strip(),
            "importe": round(importe, 2), "datos": datos or {}}


def _renglon(f: dict) -> dict:
    """El renglón completo del archivo, para volcarlo tal cual en el Excel."""
    return {k: v.isoformat()[:10] if isinstance(v, date) else v for k, v in f.items() if k and v not in (None, "")}


def _comprobante(f: dict) -> dict | None:
    cuando = fecha(f.get("fecha"))
    if not cuando:
        return None
    def n(campo):
        return numero(f.get(campo)) or 0.0
    alicuotas = ("21", "10.5", "27", "5", "2.5")
    # La hoja Ventas del FO 04-03 lleva la provincia si hay una jurisdicción nueva.
    provincia = {"provincia": str(f["provincia"]).strip()} if f.get("provincia") else {}
    return provincia | {
        "fecha": cuando, "tipo": str(f.get("tipo") or "").strip(), "numero": str(f.get("comprobante") or "").strip(),
        "nombre": str(f.get("cliente") or f.get("proveedor") or "").strip(), "cuit": cuit(f.get("cuit")),
        "condicion": str(f.get("condicion iva") or "").strip(),
        "neto": {a: n(f"neto gravado {a}%") for a in alicuotas if n(f"neto gravado {a}%")},
        "iva": {a: n(f"iva {a}%") for a in alicuotas if n(f"iva {a}%")},
        "retencion_iva": n("retencion iva"), "percepcion_iva": n("percepcion iva"),
        "percepcion_iibb": n("percepcion iibb"), "internos": n("impuestos internos"),
        "no_gravado": n("no gravado exento"), "total": n("total"),
    }


def _jurisdiccion_xubio(concepto: str):
    c = normalizar(concepto)
    if not any(t in c for t in ("ingresos brutos", "iibb", "sircreb", "sirtac")):
        return "IVA" if re.search(r"\biva\b", c) else None
    nombres = {"caba": 901, "ciudad": 901, "capital": 901, "buenos aires": 902, "catamarca": 903, "cordoba": 904,
               "corrientes": 905, "chaco": 906, "chubut": 907, "entre rios": 908, "formosa": 909, "jujuy": 910,
               "la pampa": 911, "la rioja": 912, "mendoza": 913, "misiones": 914, "neuquen": 915, "rio negro": 916,
               "salta": 917, "san juan": 918, "san luis": 919, "santa cruz": 920, "santa fe": 921,
               "santiago": 922, "tierra del fuego": 923, "tucuman": 924}
    return next((codigo for texto, codigo in nombres.items() if texto in c), None)


def _tipo(texto: str) -> str | None:
    t = normalizar(texto)
    if "percep" in t:
        return "percepcion"
    if "retenc" in t:
        return "retencion"
    return None


def _leer_provincias(filas: list[dict], salida: Lectura) -> None:
    """Ventas por Provincia de Xubio: un renglón por producto. Interesa la provincia de cada comprobante."""
    salida.clases.add("ventas_provincia")
    documentos: dict[str, dict] = {}
    for f in filas:
        documento, importe = str(f.get("documento") or "").strip(), numero(f.get("importe neto"))
        if not fecha(f.get("fecha")) or not documento or importe is None:
            continue
        clave = clave_comprobante(documento, documento)
        d = documentos.setdefault(clave, {"fecha": fecha(f.get("fecha")), "documento": documento, "nombre": str(f.get("cliente") or "").strip(),
                                          "cuit": cuit(f.get("cuit")), "provincias": {}})
        provincia = str(f.get("provincia") or "").strip()
        d["provincias"][provincia] = d["provincias"].get(provincia, 0.0) + importe
    for clave, d in documentos.items():
        repartida = d.pop("provincias")
        provincia = max(repartida, key=lambda p: abs(repartida[p]))
        if len(repartida) > 1:
            salida.avisos.append(f"{d['documento']} tiene más de una provincia ({', '.join(p or 'sin provincia' for p in repartida)}): se tomó entera para {provincia or 'ninguna'}.")
        if provincia and codigo_provincia(provincia) is None:
            salida.avisos.append(f"No se reconoció la provincia «{provincia}» de {d['documento']}: se reparte por coeficiente.")
        salida.provincias.append({"clave": clave, "provincia": provincia, "neto": round(sum(repartida.values()), 2), **d})


# --- SIRCAR: retenciones y percepciones de las demás provincias ------------------------


def _fecha_sircar(valor) -> str | None:
    """También la fecha como número de Excel (46335), que aparece al pegarla en otra planilla."""
    if isinstance(valor, (int, float)) and 36526 <= valor <= 73050:
        return (date(1899, 12, 30) + timedelta(days=int(valor))).isoformat()
    return fecha(valor)


def _provincia_escrita(textos: list[str]) -> int | None:
    """La jurisdicción que dice un título: «921 - SANTA FE», «SANTA FE - DESCARGA»."""
    for t in textos:
        if m := re.search(r"\b(9[0-2]\d)\s*[-–]\s*[^\W\d]", t):
            return int(m[1])
        if codigo := next((c for parte in re.split(r"\s+[-–(]\s*|:", t) if (c := codigo_provincia(parte))), None):
            return codigo
    return None


def _leer_sircar(filas: list[list], codigo: int | None, salida: Lectura) -> bool:
    """Lo que baja SIFERE de SIRCAR, solo o pegado en el FO 04-03. Sin `codigo`, la provincia es la del título de arriba."""
    hubo = False
    for i, fila in enumerate(filas):
        nombres = [normalizar(v) for v in fila]
        if "monto sujeto" not in nombres or not ("monto percibido" in nombres or "monto retenido" in nombres):
            continue
        hubo = True
        clase, tipo, plata = ("sircar_per", "percepcion", "monto percibido") if "monto percibido" in nombres else ("sircar_ret", "retencion", "monto retenido")
        salida.clases.add(clase)
        # La tabla puede tener otra al lado: va de la primera a la última columna seguida con título.
        a = b = nombres.index("monto sujeto")
        while a and nombres[a - 1]:
            a -= 1
        while b + 1 < len(nombres) and nombres[b + 1] and not nombres[b + 1].startswith("control"):
            b += 1
        columnas = nombres[a:b + 1]
        renglones = []
        for datos in filas[i + 1:]:
            f = {}
            for k, v in zip(columnas, datos[a:b + 1]):
                f.setdefault(k, v) if v not in (None, "") else None
            agente = re.search(r"\d{2}-?\d{8}-?\d(?!\d)", str(int(f["cuit"]) if isinstance(f.get("cuit"), float) else f.get("cuit") or f.get("agente") or ""))
            importe = numero(f.get(plata))
            if not agente or importe is None:
                if any("monto sujeto" == normalizar(v) for v in datos) or renglones:
                    break
                continue
            renglones.append((agente[0].replace("-", ""), importe, f))
        titulos = [[str(v) for v in arriba[a:b + 1] if isinstance(v, str) and v.strip()] for arriba in reversed(filas[max(i - 6, 0):i])]
        # La descarga lo dice: «Retenciones SIRCAR - Jurisdicción 921 - Período…» y «Contribuyente 30-…».
        junto = " ".join(t for renglon in titulos for t in renglon)
        dicho, de_quien = re.search(r"Jurisdicci[oó]n\s+(9[0-2]\d)\b", junto, re.I), re.search(r"Contribuyente\s+(\d{2}-\d{8}-\d)", junto, re.I)
        if de_quien:
            salida.titular = cuit(de_quien[1])
        lugar = int(dicho[1]) if dicho else codigo or next((c for t in titulos if (c := _provincia_escrita(t))), None)
        if not lugar and not renglones:
            continue
        if not lugar:
            raise ArchivoInvalido("Es de SIRCAR, pero no dice de qué provincia es. Poné el código en el nombre del archivo, por ejemplo «SIRCAR percepciones 921.xls».")
        salida.sircar.add(lugar)
        for agente, importe, f in renglones:
            nombre = re.sub(r"^[\d\s-]+", "", str(f.get("agente") or "")).strip()
            cual = f.get("comprobante") or f.get("nro comprob") or ""
            cual = str(int(cual)) if isinstance(cual, float) else str(cual)
            cuando = _fecha_sircar(f.get("fecha percepcion") or f.get("fecha retencion"))
            mes, _, anio = str(f.get("mes/ano") or "").partition("/")
            datos = _renglon({**f, "agente": nombre, "comprobante": cual, "mes": f.get("mes") or mes, "ano": f.get("ano") or anio,
                              "tipo comprobante": f.get("tipo comprobante") or f.get("tipo comprob"), "letra": f.get("letra") or f.get("letra compr") or f.get("letra comprob"),
                              "fecha percepcion": cuando if tipo == "percepcion" else None, "fecha retencion": cuando if tipo == "retencion" else None})
            salida.movimientos.append(_movimiento(clase, tipo, lugar, importe, fecha_=cuando, cuit_=agente, nombre=nombre, numero_=cual, datos=datos))
    return hubo


def _leer_tabla(firma: str, filas: list[dict], salida: Lectura) -> None:
    if firma in ("ventas", "compras"):
        salida.clases.add(firma)
        getattr(salida, firma).extend(c for c in map(_comprobante, filas) if c)
        return

    if firma == "ventas_provincia":
        _leer_provincias(filas, salida)
        return

    if firma in SIRCAR:
        return  # La provincia está fuera de la tabla: ver _leer_sircar.

    if firma == "xubio_retper":
        salida.clases.add(firma)
        for f in filas:
            importe, cuando = numero(f.get("importe")), fecha(f.get("fecha"))
            if importe is None or not cuando or "sufrida" not in normalizar(f.get("modo")):
                continue
            concepto = f"{f.get('cuenta') or ''} {f.get('concepto') or ''}"
            if any(x in normalizar(concepto) for x in ("ganancias", "cargas sociales", "seguridad social")):
                continue  # No es IVA ni Ingresos Brutos.
            impuesto, tipo = _jurisdiccion_xubio(str(f.get("concepto") or "")), _tipo(concepto)
            if "recaud" in normalizar(concepto) or "sircreb" in normalizar(concepto):
                tipo = "recaudacion"
            if impuesto is None or tipo is None:
                dato = {"fecha": cuando, "nombre": str(f.get("organizacion") or "").strip(), "numero": str(f.get("comprobante") or "").strip(),
                        "concepto": str(f.get("concepto") or "").strip(), "importe": importe}
                pesos = f"{importe:,.2f}".translate(str.maketrans(",.", ".,"))
                aviso = (f"Xubio: no se reconoció el concepto «{dato['concepto']}» de {dato['nombre'] or 'un proveedor sin nombre'}, "
                         f"comprobante {dato['numero'] or 'sin número'}, del {cuando[8:]}/{cuando[5:7]}/{cuando[:4]}: $ {pesos}.")
                salida.avisos.append(aviso)
                salida.sin_impuesto[aviso] = dato
                continue
            salida.movimientos.append(_movimiento(
                firma, tipo, impuesto, importe, origen="xubio", fecha_=cuando, cuit_=cuit(f.get("cuit")),
                nombre=f.get("organizacion"), numero_=f.get("comprobante"), datos=_renglon(f)))
        return

    if firma == "arca":
        propias: set[str] = set()
        for f in filas:
            importe = numero(f.get("importe ret./perc."))
            agente = cuit(f.get("cuit agente ret./perc."))
            if importe is None or not agente:
                continue
            # 767 SICORE-IVA y 216 SIRE-IVA. Ganancias u otros impuestos no van en esta liquidación.
            # ARCA baja un archivo por impuesto: van en clases distintas para que uno no pise al otro.
            clase = {767: "arca", 216: "arca_sire"}.get(int(numero(f.get("impuesto")) or 0))
            if not clase:
                salida.avisos.append(f"ARCA: se dejó afuera un importe de otro impuesto ({f.get('descripcion impuesto')}).")
                continue
            propias.add(clase)
            salida.movimientos.append(_movimiento(
                clase, _tipo(f.get("descripcion operacion")) or "retencion", "IVA", importe,
                fecha_=fecha(f.get("fecha ret./perc.")), cuit_=agente,
                nombre=f.get("denominacion o razon social"), numero_=f.get("numero comprobante"), datos=_renglon(f)))
        salida.clases |= propias or {"arca"}
        return

    if firma in ("sircreb", "sirtac"):
        # Los totales por provincia, en la hoja Sircreb que arma esta página.
        salida.clases.add(firma)
        for f in filas:
            codigo, importe = numero(f.get("codigo")), numero(f.get(f"importe {firma}"))
            if codigo and 901 <= codigo <= 924 and importe is not None:
                salida.movimientos.append(_movimiento(firma, "recaudacion", int(codigo), importe, nombre=firma.upper(),
                                                      datos=_renglon({"coeficiente": numero(f.get("coeficiente"))})))
        return

    if firma == "sircreb_tabla":
        # La hoja Sircreb que arma esta página: lo retenido por jurisdicción, al lado de la imagen de SIFERE.
        for f in filas:
            codigo = re.match(r"\s*(9\d\d)\b", str(f.get("jurisdiccion") or ""))
            # Sin SIRTAC: «Monto retenido» (y antes, «Tarjetas (SIRTAC)»). Con SIRTAC: «SIRCREB» y «SIRTAC».
            for clase, campos in (("sircreb", ("monto retenido", "sircreb")), ("sirtac", ("tarjetas (sirtac)", "sirtac"))):
                importe = next((numero(f[c]) for c in campos if f.get(c) not in (None, "")), None)
                if codigo and importe:
                    salida.clases.add(clase)
                    salida.movimientos.append(_movimiento(clase, "recaudacion", int(codigo[1]), importe, nombre=clase.upper()))
        return

    if firma == "arba_tarj":
        salida.clases.add(firma)
        for f in filas:
            importe, agente = numero(f.get("importe tarjetas")), cuit(f.get("cuit agente"))
            if importe is not None and agente:
                salida.movimientos.append(_movimiento(firma, "recaudacion", 902, importe, fecha_=fecha(f.get("fecha")), cuit_=agente,
                                                      nombre=f.get("agente"), numero_=f.get("comprobante")))
        return

    # AGIP
    campo, tipo = {"agip_per": ("monto percibido", "percepcion"), "agip_ret": ("monto retenido", "retencion"),
                   "agip_banc": ("imprecaudporjuris", "recaudacion")}[firma]
    clase = "sircreb" if firma == "agip_banc" else firma
    salida.clases.add(clase)
    for f in filas:
        importe, agente = numero(f.get(campo)), cuit(f.get("cuit"))
        # En la hoja Sircreb, debajo de lo de AGIP está pegado lo de ARBA: trae una fecha donde va el nombre.
        if importe is None or not agente or fecha(f.get("razonsocial")):
            continue
        salida.movimientos.append(_movimiento(
            clase, tipo, 901, importe, cuit_=agente, nombre=f.get("razon social") or f.get("razonsocial"),
            fecha_=fecha(f.get("fecha percepcion") or f.get("fecha retencion") or f.get("fechapresentacion")),
            numero_=f.get("n° comprobante") or f.get("no comprobante") or f.get("cbu"), datos=_renglon(f)))


# --- ARBA: descarga «para importar» -------------------------------------------------

_ARBA = {"P": ("arba_per", "percepcion"), "R": ("arba_ret", "retencion"),
         "B": ("arba_banc", "recaudacion"), "T": ("arba_tarj", "recaudacion")}
_ARBA_VIEJO = re.compile(r"^(\d{11})\d{8}(\d{8})\d{4}\s+[\d.]+\s+(\d+\.\d{2})[A-Z]{1,2}\s*$")
_ARBA_VIEJO_BANCO = re.compile(r"^(\d{11})(\d{8})\s+(\d+\.\d{2})\d{20,}\s*$")

# Lo que baja hoy «Descarga para Importar»: ancho fijo, sin separadores y con coma decimal.
# Empieza con el tipo de registro (2) y la jurisdicción (902); el importe ocupa los últimos 15 lugares.
_ARBA_FIJO = re.compile(r"^\d{2}902(\d{2}-\d{8}-\d)(\d{2}/\d{2}/\d{4})(\d{5})(\d{20})([A-Z])([A-Z ])([\d-]{12},\d{2})\s*$")
_ARBA_FIJO_BANCO = re.compile(r"^\d{2}902(\d{2}-\d{8}-\d)(\d{4})/(\d{2})(\d{22})[A-Z]{2}[A-Z]([\d-]{12},\d{2})\s*$")
_ARBA_FIJO_INICIO = re.compile(r"^\d{2}902\d{2}-\d{8}-\d")


def _importe_fijo(texto: str) -> float | None:
    """«000000000441,14»; si es negativo, el signo puede venir delante o entre los ceros."""
    m = re.fullmatch(r"0*(-?)(\d+),(\d{2})", texto)
    return float(f"{m[1]}{m[2]}.{m[3]}") if m else None


def _leer_arba_fijo(texto: str, letra: str, salida: Lectura) -> None:
    clase, tipo = _ARBA[letra]
    salida.clases.add(clase)
    for linea in filter(str.strip, texto.splitlines()):
        comprobante, banco = _ARBA_FIJO.match(linea), _ARBA_FIJO_BANCO.match(linea)
        if comprobante:
            agente, dia, punto, nro, letra_comprobante, letra_, monto = comprobante.groups()
            cuando, numero_, datos = fecha(dia), f"{punto}-{int(nro):08d}", {"tipo": letra_comprobante, "letra": letra_.strip()}
        elif banco:
            agente, anio, mes, numero_, monto = banco.groups()
            letra_comprobante, cuando, datos = "", fecha(f"{anio}-{mes}-01"), {}
        else:
            agente = cuando = monto = None
        importe = _importe_fijo(monto) if monto else None
        if importe is None or not cuando:
            # Un renglón que no se entiende no se puede saltear: cambiaría el importe a pagar.
            raise ArchivoInvalido(f"ARBA: no se entiende el renglón «{linea[:80]}».")
        if letra_comprobante == "C" and importe > 0:
            salida.avisos.append(f"ARBA: la nota de crédito {numero_} vino con importe positivo: revisá si tiene que restar.")
        salida.movimientos.append(_movimiento(clase, tipo, 902, importe, fecha_=cuando, cuit_=cuit(agente), numero_=numero_, datos=datos))


def _letra_arba(nombre: str) -> str | None:
    """P, R, B o T según el nombre (…CP102026.TXT, planillaDeducciones…_P.xls) o el que le pone el bot."""
    m = re.search(r"\d+C([PRBT])\d+", nombre.upper()) or re.search(r"DEDUCCIONES.*_([PRBT])\b", nombre.upper())
    if m:
        return m.group(1)
    plano = normalizar(nombre)
    for texto, letra in (("percep", "P"), ("retenc", "R"), ("bancar", "B"), ("tarjeta", "T")):
        if texto in plano:
            return letra
    return None


def _fila_arba(celdas: list) -> tuple[str, str, str, float] | None:
    """(cuit, fecha, número, importe) de un renglón separado en campos."""
    celdas = [c for c in celdas]
    while celdas and celdas[-1] in (None, ""):
        celdas.pop()
    if len(celdas) < 4 or not cuit(celdas[0]) or not fecha(celdas[1]):
        return None
    importe = numero(celdas[-1])
    if importe is None:
        return None
    punto, nro = (celdas[4], celdas[6]) if len(celdas) >= 11 else ("", "")
    comprobante = f"{punto}-{nro}" if str(nro).strip() not in ("", "0") else str(celdas[5] if len(celdas) >= 11 else "").strip()
    return cuit(celdas[0]), fecha(celdas[1]), comprobante.strip("-"), importe


def _leer_arba_detalle(filas: list[list], clase: str, tipo: str, salida: Lectura) -> bool:
    """El Excel de «Ver detalle»: trae encabezado, con una columna «Importe»."""
    for i, encabezado in enumerate(filas):
        nombres = [normalizar(v) for v in encabezado]
        c_cuit = next((c for c, n in enumerate(nombres) if "cuit" in n), None)
        if "importe" in nombres and c_cuit is not None:
            break
    else:
        return False

    def columna(*partes):
        return next((c for c, n in enumerate(nombres) if any(p in n for p in partes)), None)

    def valor(fila, c):
        return fila[c] if c is not None and c < len(fila) else None

    c_importe, c_fecha = nombres.index("importe"), columna("fecha")
    c_nombre, c_numero = columna("razon", "denominacion", "nombre"), columna("comprobante", "numero")
    for fila in filas[i + 1:]:
        agente, importe, cuando = cuit(valor(fila, c_cuit)), numero(valor(fila, c_importe)), fecha(valor(fila, c_fecha))
        if not agente and not cuando:
            continue  # Total o renglón vacío.
        if not agente or importe is None:
            raise ArchivoInvalido(f"ARBA: no se entiende el renglón «{' '.join(str(c or '') for c in fila)[:80]}».")
        salida.movimientos.append(_movimiento(clase, tipo, 902, importe, fecha_=cuando, cuit_=agente,
                                              nombre=valor(fila, c_nombre), numero_=valor(fila, c_numero)))
    return True


def _leer_arba(filas: list[list], letra: str, salida: Lectura) -> None:
    clase, tipo = _ARBA[letra]
    salida.clases.add(clase)
    if _leer_arba_detalle(filas, clase, tipo, salida):
        return
    for fila in filas:
        if not any(str(c or "").strip() for c in fila):
            continue
        dato = _fila_arba(fila)
        if dato is None and len(fila) == 1:
            linea = str(fila[0])
            viejo = _ARBA_VIEJO.match(linea) or _ARBA_VIEJO_BANCO.match(linea)
            if viejo:
                dato = (viejo[1], fecha(viejo[2]), "", float(viejo[3]))
        if dato is None:
            # Un renglón que no se entiende no se puede saltear: cambiaría el importe a pagar.
            raise ArchivoInvalido(f"ARBA: no se entiende el renglón «{' '.join(str(c or '') for c in fila)[:80]}».")
        agente, cuando, nro, importe = dato
        salida.movimientos.append(_movimiento(clase, tipo, 902, importe, fecha_=cuando, cuit_=agente, numero_=nro, datos=_renglon(
            {"tipo": fila[2], "letra": fila[3]} if len(fila) >= 11 and tipo != "recaudacion" else {})))


# --- SIRCREB (PDF) y SIRTAC (Excel o PDF) --------------------------------------------------

_MONTO = r"-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+[.,]\d{2}"
_RENGLON = re.compile(r"^\s*(9[0-2]\d)\b(.*)$")


def _texto_pdf(contenido: bytes) -> str:
    import pypdfium2

    try:
        pdf = pypdfium2.PdfDocument(contenido)
        return "\n".join(p.get_textpage().get_text_bounded() for p in pdf)
    except pypdfium2.PdfiumError as e:
        raise ArchivoInvalido("No se pudo abrir el PDF.") from e


def _montos_por_jurisdiccion(clase: str, seccion: str, salida: Lectura) -> None:
    """Cada jurisdicción es un código, un nombre y a veces el coeficiente; el importe lleva «$»."""
    partes = re.split(r"\b(9[0-2]\d)\b(?=\s*[-–]?\s*[^\W\d])", seccion)
    for codigo, resto in zip(partes[1::2], partes[2::2]):
        montos = re.findall(rf"\$\s*({_MONTO})", resto) or re.findall(rf"(?<![\d.,])({_MONTO})(?![\d%])", resto)
        if len(montos) > 1 and "$" not in resto:
            raise ArchivoInvalido(f"{clase.upper()}: no queda claro cuál es el importe de {codigo}. Bajalo en Excel.")
        if montos:
            coeficiente = re.search(r"(?<![\d.,$])\d,\d{4}(?!\d)", resto)
            salida.movimientos.append(_movimiento(clase, "recaudacion", int(codigo), numero(montos[0]) or 0.0, nombre=clase.upper(),
                                                  datos={"coeficiente": numero(coeficiente[0])} if coeficiente else {}))


def _leer_sirtac_pdf(texto: str, salida: Lectura) -> None:
    salida.clases.add("sirtac")
    seccion = re.search(r"Distribuci[oó]n total por jurisdicci[oó]n(.*?)(?:\n\s*Total\b|Detalle de operaciones|$)",
                        texto, re.DOTALL | re.IGNORECASE)
    if not seccion:
        raise ArchivoInvalido("El PDF de SIRTAC no trae la distribución por jurisdicción.")
    _montos_por_jurisdiccion("sirtac", seccion[1], salida)


def _leer_sircreb(texto: str, salida: Lectura) -> None:
    salida.clases.add("sircreb")
    seccion = re.search(r"Distribuci[oó]n y coeficientes por Jurisdicci[oó]n(.*?)(?:Jurisdicciones no inclu|$)",
                        texto, re.DOTALL | re.IGNORECASE)
    if not seccion:
        if not re.search(r"no\s+fue\s+incluido", texto, re.IGNORECASE):
            raise ArchivoInvalido("El PDF de SIRCREB no trae la distribución por jurisdicción.")
        return
    antes = len(salida.movimientos)
    _montos_por_jurisdiccion("sircreb", seccion[1], salida)
    # De qué banco salió: va como detalle, la cuenta se hace con el total de cada provincia.
    bancos = re.search(r"Distribuci[oó]n por CBU(.*)", texto, re.DOTALL | re.IGNORECASE)
    detalle = [{"cuit": cuit(c), "nombre": " ".join(nombre.split()), "cbu": cbu, "importe": numero(importe)} for c, nombre, cbu, importe
               in re.findall(rf"(\d{{2}}-\d{{8}}-\d)\s*\|\s*(.+?)\s+(\d{{22}})\s+\$\s*({_MONTO})", bancos[1] if bancos else "", re.DOTALL)]
    if detalle and len(salida.movimientos) > antes:
        salida.movimientos[antes]["datos"]["bancos"] = detalle


def _leer_sirtac(filas: list[list], salida: Lectura) -> None:
    salida.clases.add("sirtac")
    for titulo in ("monto distribuido", "monto retenido"):
        for i, fila in enumerate(filas):
            columna = next((c for c, v in enumerate(fila) if titulo in normalizar(v)), None)
            if columna is None:
                continue
            for datos in filas[i + 1:]:
                textos = [str(v).strip() for v in datos if v not in (None, "")]
                if textos and normalizar(textos[0]).startswith("total"):
                    break
                codigo = next((int(m[1]) for v in textos if (m := _RENGLON.match(v)) and 901 <= int(m[1]) <= 924), None)
                importe = numero(datos[columna]) if columna < len(datos) else None
                if codigo and importe is not None:
                    salida.movimientos.append(_movimiento("sirtac", "recaudacion", codigo, importe, nombre="SIRTAC"))
            return
    if any(_RENGLON.match(str(v)) for fila in filas for v in fila if v):
        raise ArchivoInvalido("El Excel de SIRTAC no trae la columna «Monto Distribuido».")


# --- Papel de trabajo FO 04-03 --------------------------------------------------------


def con_variable(liq: list[list]) -> bool:
    """Si la hoja «Liq» trae la columna VARIABLE, entre IMPUESTO y RETENCIONES."""
    return any(len(f) > 9 and normalizar(f[0]) == "jurisdiccion" and normalizar(f[9]) == "variable" for f in liq)


def sin_variable(liq: list[list]) -> list[list]:
    """La hoja con las columnas de siempre."""
    return [f[:9] + f[10:] for f in liq] if con_variable(liq) else liq


def _variable_de(liq: list[list], i: int, codigo: int) -> list[dict]:
    """La hoja dice el importe: de ahí sale el porcentaje. Si no da justo, no se inventa."""
    f = [numero(v) if isinstance(v, (int, float)) else None for v in liq[i - 1]]
    importe, impuesto = f[9] or 0.0, round((f[7] or 0.0) * (f[4] or 0.0), 2)
    if codigo == 901 and i < len(liq):
        impuesto += numero(liq[i][8]) or 0.0  # la fila de transporte
    if not importe or not impuesto:
        return []
    porcentaje = round(abs(importe) / impuesto * 100, 2)
    if abs(round(impuesto * porcentaje / 100, 2) - abs(importe)) > 0.011:
        return []
    return [{"signo": "suma" if importe > 0 else "resta", "porcentaje": porcentaje, "sobre": "impuesto", "motivo": ""}]


def _leer_papel(hojas: dict[str, list[list]], liq: list[list]) -> dict:
    """Coeficientes, alícuotas, saldos y datos del cliente de la hoja «Liq»."""
    completa, trae_variable = liq, con_variable(liq)
    liq = sin_variable(liq)

    def celda(fila: int, columna: int):
        return liq[fila - 1][columna - 1] if len(liq) >= fila and len(liq[fila - 1]) >= columna else None

    papel = {"cliente": "", "cuit": "", "vencimiento": None, "periodo_cabecera": None, "jurisdicciones": [],
             "transporte": {"base": 0.0, "alicuota": 2.0},
             "iva": {"ajuste_cf": 0.0, "saldo_tecnico": 0.0, "saldo_libre": 0.0, "compensaciones": 0.0}}
    en_jurisdicciones = False
    for i, fila in enumerate(liq, start=1):
        rotulo = normalizar(fila[0]) if fila else ""
        if rotulo.startswith("cliente"):
            papel["cliente"] = str(celda(i, 2) or "").strip()
        elif rotulo.startswith("cuit"):
            papel["cuit"] = cuit(celda(i, 2))
        elif rotulo.startswith("periodo"):
            papel["periodo_cabecera"] = (fecha(celda(i, 2)) or "")[:7] or None
        elif rotulo.startswith("vencimiento"):
            papel["vencimiento"] = fecha(celda(i, 2))
        elif rotulo == "jurisdiccion":
            en_jurisdicciones = True
        elif en_jurisdicciones and (m := re.match(r"(9[0-2]\d)\b", rotulo)):
            # La segunda fila de CABA es la de transporte automotor: no lleva coeficiente propio.
            if isinstance(celda(i, 2), str):
                papel["transporte"]["alicuota"] = round((numero(celda(i, 8)) or 0.02) * 100, 4)
                continue
            dato = {"codigo": int(m[1]), "coeficiente": numero(celda(i, 2)) or 0.0,
                    "alicuota": round((numero(celda(i, 8)) or 0.0) * 100, 4),
                    "ajuste_base": numero(celda(i, 4)) or 0.0, "saldo_anterior": numero(celda(i, 15)) or 0.0}
            # Sin coeficiente y con base: es una jurisdicción nueva, que tributa por sus propias ventas.
            if not dato["coeficiente"] and numero(celda(i, 3)):
                dato["nueva"] = True
            if trae_variable and (variable := _variable_de(completa, i, dato["codigo"])):
                dato["variables"] = variable
            if dato["coeficiente"] or dato.get("nueva") or dato["ajuste_base"] or dato["saldo_anterior"]:
                papel["jurisdicciones"].append(dato)
        elif rotulo.startswith("liquidacion iva"):
            en_jurisdicciones = False
        # Los saldos anteriores están entre «Saldo a Favor Per. Ant.» y «Saldo final».
        if len(fila) > 4:
            etiqueta = normalizar(celda(i, 4))
            final_visto = any(normalizar(f[1]).startswith("saldo final") for f in liq[:i] if len(f) > 1)
            valor = numero(celda(i, 5)) or 0.0
            if etiqueta == "ajuste":
                papel["iva"]["ajuste_cf"] = valor
            elif etiqueta == "i parrafo" and not final_visto:
                papel["iva"]["saldo_tecnico"] = valor
            elif etiqueta == "ii parrafo" and not final_visto:
                papel["iva"]["saldo_libre"] = valor
            elif etiqueta == "compensaciones":
                papel["iva"]["compensaciones"] = valor
    # Base de la actividad de transporte (celda A40, sin rótulo).
    papel["transporte"]["base"] = numero(celda(40, 1)) or 0.0
    return papel


def _leer_ret_y_per(filas: list[list], salida: Lectura) -> None:
    """La hoja «Ret y Per» de un FO 04-03 armado por esta misma página."""
    clases = {titulo: clase for clase, titulo in CLASES.items()}
    for f in filas:
        if len(f) < 9 or f[8] not in clases:
            continue
        m = _movimiento(clases[f[8]], f[2], f[1], numero(f[7]) or 0.0, fecha_=fecha(f[3]), cuit_=cuit(f[4]) or "", nombre=f[5], numero_=f[6])
        salida.movimientos.append(m | {"origen": str(f[0]).lower()})
        salida.clases.add(clases[f[8]])


def _leer_fo(hojas: dict[str, list[list]], nombre_liq: str) -> Lectura:
    salida = Lectura()
    for nombre, filas in hojas.items():
        hoja = normalizar(nombre)
        if not re.match(r"ventas|compras|per iibb|ret iibb|sircreb|ret y per", hoja):
            continue
        if filas and [normalizar(v) for v in filas[0][:3]] == ["origen", "impuesto", "tipo"]:
            _leer_ret_y_per(filas[1:], salida)
            continue
        for nombres, datos in _tablas(filas):
            _leer_tabla(_firma(nombres), datos, salida)
        _leer_sircar(filas, None, salida)
        # Lo de ARBA está pegado sin encabezado: se reconoce por la forma del renglón.
        letra = {"per iibb": "P", "ret iibb": "R", "sircreb": "B"}.get(hoja)
        if letra:
            renglones = []
            for fila in filas:
                for c, valor in enumerate(fila[:-3]):
                    # Solo el texto pegado: las tablas con encabezado traen el CUIT en otra columna.
                    if cuit(valor) and fecha(fila[c + 1]):
                        # Las retenciones van en 6 columnas, salvo que estén pegadas como las baja ARBA, en 11.
                        entero = len(fila) > c + 10 and numero(fila[c + 10]) is not None and str(fila[c + 4] or "").strip().isdigit()
                        largo = 11 if letra != "R" or entero else 6
                        renglones.append(fila[c:c + largo])
                        break
            _leer_arba(renglones, letra, salida)
    # El papel trae todo: lo que figura «Sin Retenciones» está cargado y en cero.
    salida.clases |= {"ventas", "compras", "agip_per", "agip_ret", "arba_per", "arba_ret", "arba_banc", "arca", "xubio_retper"}

    salida.papel = _leer_papel(hojas, hojas[nombre_liq])
    meses = Counter(c["fecha"][:7] for c in salida.ventas + salida.compras)
    if not meses:
        raise ArchivoInvalido("El papel de trabajo no tiene comprobantes en las hojas Ventas y Compras.")
    salida.papel["periodo"] = meses.most_common(1)[0][0]
    cabecera = salida.papel["periodo_cabecera"]
    if cabecera and cabecera != salida.papel["periodo"]:
        salida.avisos.append(
            f"El encabezado del Excel dice período {cabecera[5:]}/{cabecera[:4]}, pero los comprobantes son de "
            f"{salida.papel['periodo'][5:]}/{salida.papel['periodo'][:4]}. Se usó el de los comprobantes.")
    return salida


# --- Entrada --------------------------------------------------------------------------


def _leer_zip(contenido: bytes) -> Lectura:
    salida = Lectura()
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        archivos = [i for i in z.infolist() if not i.is_dir()]
        if sum(i.file_size for i in archivos) > MAX_DESCOMPRIMIDO:
            raise ArchivoInvalido("El archivo comprimido es demasiado grande.")
        for info in archivos:
            salida.sumar(leer(info.filename.rsplit("/", 1)[-1], z.read(info)))
    return salida


def verificar(lectura: Lectura, cuit_cliente: str, periodo: str) -> None:
    """Frena un archivo de otro contribuyente o de otro mes: pisaría lo bueno sin que se note."""
    if lectura.titular and lectura.titular != cuit_cliente:
        raise ArchivoInvalido(f"es del CUIT {lectura.titular} y esta liquidación es del {cuit_cliente}. No se cargó.")
    # Las recaudaciones bancarias traen la fecha de presentación, que es del mes siguiente.
    fechas = [c["fecha"] for c in lectura.ventas + lectura.compras + lectura.provincias]
    fechas += [m["fecha"] for m in lectura.movimientos if m["fecha"] and m["tipo"] != "recaudacion"]
    if len(fechas) >= 3 and not any(f.startswith(periodo) for f in fechas):
        meses = sorted({f"{f[5:7]}/{f[:4]}" for f in fechas})
        raise ArchivoInvalido(f"es de otro mes: trae {', '.join(meses[:3])} y esta liquidación es de {periodo[5:]}/{periodo[:4]}. No se cargó.")


def leer(nombre: str, contenido: bytes) -> Lectura:
    """Reconoce el archivo por lo que tiene adentro y lo lee."""
    try:
        lectura = _leer(nombre, contenido)
        m = re.search(r"(?<!\d)(\d{11})C[PRBT]\d|\bRP-(\d{11})-", nombre.upper())
        lectura.titular = lectura.titular or (m and (m[1] or m[2])) or ""
        if re.search(r"\bRP-\d{11}-", nombre.upper()) and nombre.lower().endswith(".zip"):
            # La «Descarga para Importar» viene completa: el tipo que no trae es porque no hubo.
            lectura.clases |= {clase for clase, _ in _ARBA.values()}
        return lectura
    except ArchivoInvalido:
        raise
    except Exception as e:
        raise ArchivoInvalido("No se pudo leer: el archivo está dañado o no es del formato esperado.") from e


def _leer(nombre: str, contenido: bytes) -> Lectura:
    plano = normalizar(nombre)
    if contenido[:4] == b"PK\x03\x04" and plano.endswith(".zip"):
        return _leer_zip(contenido)

    if re.match(r"agip - .*\.txt$|sifere web - |libro iva digital|.*\bf2002\b", plano):
        raise NoHaceFalta("Este archivo no hace falta para la liquidación.")

    salida = Lectura()
    if contenido[:5] == b"%PDF-":
        texto = _texto_pdf(contenido)
        if plano.startswith("sirtac") or "distribucion total por jurisdiccion" in normalizar(texto):
            _leer_sirtac_pdf(texto, salida)
            return salida
        if "sircreb" not in normalizar(texto) and "sircreb" not in plano:
            raise ArchivoInvalido("El PDF no es el de SIRCREB ni el de SIRTAC.")
        _leer_sircreb(texto, salida)
        return salida

    # ARBA puede informar un período sin movimientos con un archivo vacío.
    if not contenido.strip() and _letra_arba(nombre):
        salida.clases.add(_ARBA[_letra_arba(nombre)][0])
        return salida

    texto = contenido.decode("latin-1")
    if _ARBA_FIJO_INICIO.match(texto) and _letra_arba(nombre):
        _leer_arba_fijo(texto, _letra_arba(nombre), salida)
        return salida

    hojas = _hojas(nombre, contenido)
    liq = next((h for h in hojas if re.match(r"liq\b", normalizar(h))), None)
    if {"RetIIBB", "PerIIBB", "RetPerIVA"} <= set(hojas):
        raise NoHaceFalta("Es el papel auxiliar que arma la app de escritorio: cargá los archivos con los que se hizo.")
    if liq and any(normalizar(h).startswith("ventas") for h in hojas):
        return _leer_fo(hojas, liq)

    del_nombre = re.search(r"(?<!\d)(9[0-2]\d)(?!\d)", nombre)
    for filas in hojas.values():
        _leer_sircar(filas, int(del_nombre[1]) if del_nombre else None, salida)
        for nombres, datos in _tablas(filas):
            _leer_tabla(_firma(nombres), datos, salida)
    if salida.clases:
        return salida

    todas = [f for filas in hojas.values() for f in filas]
    if "sirtac" in plano:
        _leer_sirtac(todas, salida)
        return salida
    if "arba" in plano or plano.startswith("planilladeducciones") or re.search(r"\d+c[prbt]\d+", plano) or (todas and (_fila_arba(todas[0]) or _ARBA_VIEJO.match(str(todas[0][0])))):
        letra = _letra_arba(nombre)
        if not letra:
            raise ArchivoInvalido("Es de ARBA, pero el nombre no dice si son percepciones, retenciones o recaudaciones bancarias.")
        _leer_arba(todas, letra, salida)
        return salida
    raise ArchivoInvalido("No se reconoce el archivo. Van los Libros IVA de Xubio, las descargas de AGIP, ARBA, ARCA, SIRCREB y SIRTAC, o el FO 04-03 completo.")
