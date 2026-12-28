"""Clientes desde un Excel o un texto: lee lo que trae, dice qué cambiaría y recién después guarda."""

from __future__ import annotations

import csv
import io
import json
import re
import warnings
from zipfile import BadZipFile

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .calculo import JURISDICCIONES
from .credenciales import SISTEMAS
from .lectores import ArchivoInvalido, _hojas, _texto, normalizar

# Las de siempre, para cuando el archivo no las trae.
ALICUOTA_HABITUAL = {901: 3.0, 902: 1.5}

_NOMBRES = {normalizar(nombre): codigo for codigo, nombre in JURISDICCIONES.items()} | {
    "capital federal": 901, "ciudad autonoma de buenos aires": 901, "ciudad de buenos aires": 901, "c.a.b.a.": 901, "c.a.b.a": 901,
    "provincia de buenos aires": 902, "pcia de buenos aires": 902, "pcia. de buenos aires": 902, "prov. de buenos aires": 902,
    "bs as": 902, "bs. as.": 902, "pba": 902,
}
_LUGAR = "|".join(re.escape(n) for n in sorted(_NOMBRES, key=len, reverse=True))
_CODIGO = r"9(?:0[1-9]|1\d|2[0-4])"
_JURISDICCION = re.compile(rf"(?<![\w.,-])(?:({_CODIGO})\s*[-–]?\s*)?({_LUGAR})(?!\w)|(?<![\w.,-])({_CODIGO})(?![\w.,])")
_CUIT = re.compile(r"(?<![\d-])\d{2}[-. ]?\d{8}[-. ]?\d(?![\d-])")
_NUMERO = re.compile(r"\d+(?:[.,]\d+)?\s*%?")

_CAMPOS = {
    "nombre": ("nombre", "cliente", "razon social", "empresa", "denominacion", "nombre del cliente", "nombre o razon social"),
    "cuit": ("cuit", "cuit cliente", "cuit del cliente", "cuit empresa", "cuit de la empresa", "cuit representado", "n cuit", "nro cuit"),
    "categoria": ("categoria", "condicion", "condicion iva", "condicion frente al iva"),
    "sirtac": ("sirtac", "tiene sirtac"),
    "jurisdiccion": ("jurisdiccion", "provincia"),
    "coeficiente": ("coeficiente", "coef", "coeficiente unificado"),
    "alicuota": ("alicuota", "alicuota iibb"),
}
_CLAVE = {"clave", "contrasena", "password", "pass"}


def _codigo(m: re.Match) -> int:
    return int(m[3]) if m[3] else _NOMBRES[m[2]]


def _campo(encabezado) -> tuple[str, object] | None:
    """Qué dato es una columna o un rótulo. Da igual cómo esté escrito: mayúsculas, acentos, guiones."""
    plano = normalizar(encabezado)
    h = re.sub(r"[^a-z0-9]+", " ", plano).strip()
    for campo, nombres in _CAMPOS.items():
        if h in nombres:
            return campo, None
    palabras = set(h.split())
    sistema = next((s for s in SISTEMAS if s in palabras), None)
    if not sistema:
        sistema = "agip" if "clave ciudad" in h else "arca" if "clave fiscal" in h or h in ("cuit login", "cuit ingreso", "cuit de ingreso") else None
    if sistema:
        if "representado" in palabras:
            return "cuit", None
        if palabras & _CLAVE:
            return "clave", sistema
        if palabras <= {sistema, "usuario", "cuit", "login", "ingreso", "de", "en", "para"} or h.startswith("cuit "):
            return "usuario", sistema
        return None
    lugar = _JURISDICCION.search(plano)
    if lugar:
        resto = re.sub(r"[^a-z]+", " ", plano[:lugar.start()] + " " + plano[lugar.end():]).split()
        if any(p.startswith("alic") for p in resto):
            return "alicuota", _codigo(lugar)
        if not resto or any(p.startswith("coef") for p in resto):
            return "coeficiente", _codigo(lugar)
    return None


def _numero(valor) -> float | None:
    """Acá no hay miles: «0.5586», «0,5586» y «1.500» tienen decimales. «55,86%» es 55,86."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    s = re.sub(r"[%\s]", "", str(valor)).replace(",", ".")
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None


def _coeficiente(valor) -> float | None:
    n = _numero(valor)
    if n is None:
        return None
    return round(n / 100 if n > 1 or "%" in str(valor) else n, 6)


def _categoria(texto) -> str | None:
    t = normalizar(texto)
    return "mono" if re.search(r"\bmono", t) else "ri" if re.search(r"\b(responsable|resp|inscripto|ri)\b", t) else None


def _nuevo(renglon: str) -> dict:
    return {"renglon": renglon, "nombre": "", "cuit": "", "categoria": None, "sirtac": None, "jurisdicciones": {}, "claves": {}, "avisos": []}


def _poner(c: dict, campo: tuple[str, object], valor) -> None:
    que, cual = campo
    texto = str(valor if valor is not None else "").strip()
    if not texto:
        return
    if que == "cuit":
        # Excel guarda como número el CUIT escrito sin guiones.
        c["cuit"] = re.sub(r"\D", "", str(int(valor)) if isinstance(valor, float) else texto)
    elif que == "categoria":
        c["categoria"] = _categoria(texto)
        if not c["categoria"]:
            c["avisos"].append(f"No se entendió la categoría «{texto}».")
    elif que == "sirtac":
        c["sirtac"] = {"si": True, "s": True, "x": True, "1": True, "true": True, "no": False, "n": False, "0": False, "false": False}.get(normalizar(texto))
        if c["sirtac"] is None:
            c["avisos"].append(f"SIRTAC: «{texto}» tiene que ser Sí o No.")
    elif que in ("usuario", "clave"):
        if isinstance(valor, float) and valor == int(valor):
            texto = str(int(valor))
        c["claves"].setdefault(cual, {})[que] = texto
    elif que in ("coeficiente", "alicuota"):
        if que == "coeficiente" and normalizar(texto) in ("nueva", "nuevo"):
            c["jurisdicciones"].setdefault(cual, {}).update(coeficiente=0.0, nueva=True)
            return
        n = _coeficiente(valor) if que == "coeficiente" else _numero(valor)
        if n is None:
            c["avisos"].append(f"{'Coeficiente' if que == 'coeficiente' else 'Alícuota'} de {JURISDICCIONES[cual]}: «{texto}» no es un número.")
        else:
            c["jurisdicciones"].setdefault(cual, {})[que] = n
    else:
        c[que] = re.sub(r"\s+", " ", texto)


# --- Planilla con encabezados ------------------------------------------------------------


def _libro(nombre: str, contenido: bytes) -> dict[str, list[list]]:
    if contenido[:4] != b"PK\x03\x04":
        return _hojas(nombre, contenido)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        libro = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True)

    def valor(celda):
        # Una celda con formato de porcentaje guarda 0,03 y muestra 3 %.
        if isinstance(celda.value, (int, float)) and not isinstance(celda.value, bool) and "%" in (celda.number_format or ""):
            return f"{round(celda.value * 100, 6)}%"
        return celda.value
    return {h.title: [[valor(c) for c in fila] for fila in h.iter_rows()] for h in libro.worksheets}


def _encabezado(filas: list[list]) -> int | None:
    for i, fila in enumerate(filas[:30]):
        campos = {c for v in fila if isinstance(v, str) and (c := _campo(v))}
        if len(campos) > 1 and campos & {("nombre", None), ("cuit", None)}:
            return i
    return None


def _de_planilla(filas: list[list], inicio: int) -> tuple[list[dict], list[str]]:
    titulos = filas[inicio]
    campos = [_campo(v) if v not in (None, "") else None for v in titulos]
    sobran = [str(v).strip() for v, c in zip(titulos, campos) if v not in (None, "") and not c]
    avisos = [f"Columnas que no se usan: {', '.join(sobran)}."] if sobran else []
    clientes: list[dict] = []
    for n, fila in enumerate(filas[inicio + 1:], inicio + 2):
        if not any(str(v if v is not None else "").strip() for v in fila):
            continue
        if any(str(v or "").strip() for v in fila[len(campos):]):
            raise ArchivoInvalido(f"La fila {n} tiene más datos que columnas. Separá las columnas con punto y coma.")
        c, suelto = _nuevo(f"Fila {n}"), {}
        for campo, valor in zip(campos, fila):
            if not campo:
                continue
            if campo[0] == "jurisdiccion" or (campo[0] in ("coeficiente", "alicuota") and campo[1] is None):
                suelto[campo[0]] = valor
            else:
                _poner(c, campo, valor)
        # También vale una fila por jurisdicción, repitiendo o no el cliente.
        if str(suelto.get("jurisdiccion") or "").strip():
            lugar = _JURISDICCION.search(normalizar(str(suelto["jurisdiccion"]).removesuffix(".0")))
            if lugar:
                for que in ("coeficiente", "alicuota"):
                    _poner(c, (que, _codigo(lugar)), suelto.get(que))
            else:
                c["avisos"].append(f"No se reconoció la jurisdicción «{suelto['jurisdiccion']}».")
            if not c["nombre"] and not c["cuit"] and clientes:
                _sumar(clientes[-1], c)
                continue
        clientes.append(c)
    return clientes, avisos


# --- Texto suelto ------------------------------------------------------------------------


def _poner_jurisdicciones(c: dict, texto: str) -> bool:
    """«CABA 0,5586 al 3%, Buenos Aires 0,4414 al 1,5%»: primero el coeficiente y después la alícuota."""
    lugares = list(_JURISDICCION.finditer(texto))
    hubo = False
    for i, lugar in enumerate(lugares):
        tramo = texto[lugar.end():lugares[i + 1].start() if i + 1 < len(lugares) else len(texto)]
        puestos, hasta = set(), 0
        for n in _NUMERO.finditer(tramo):
            antes, hasta = tramo[hasta:n.start()], n.end()
            que = "coeficiente" if "coef" in antes else "alicuota" if "alic" in antes or "coeficiente" in puestos else "coeficiente"
            if que not in puestos:
                _poner(c, (que, _codigo(lugar)), n[0])
                puestos.add(que)
                hubo = True
    return hubo


def _de_texto(texto: str) -> tuple[list[dict], list[str]]:
    clientes: list[dict] = []
    avisos: list[str] = []
    actual: dict | None = None

    def abrir(n: int) -> dict:
        clientes.append(_nuevo(f"Renglón {n}"))
        return clientes[-1]

    for n, crudo in enumerate(texto.splitlines(), 1):
        linea = crudo.strip().lstrip("•*-").strip()
        if not linea:
            # Un renglón vacío separa clientes, salvo que el de arriba todavía no tenga CUIT.
            if actual and actual["cuit"]:
                actual = None
            continue
        rotulo = re.match(r"([^:=]{2,40}?)\s*[:=]\s*(.+)$", linea)
        campo = _campo(rotulo[1]) if rotulo and not _CUIT.search(rotulo[1]) else None
        if campo and campo[0] in ("usuario", "clave", "categoria", "alicuota") and (campo[1] or campo[0] == "categoria"):
            if not actual:
                actual = clientes[-1] if clientes else abrir(n)
            valor = rotulo[2].strip()
            # «AGIP: 20-12345678-6 / clave» trae las dos cosas.
            dos = re.fullmatch(rf"({_CUIT.pattern})(?:\s*[/|,;]\s*|\s+)(\S.*)", valor) if campo[0] == "usuario" else None
            if dos:
                _poner(actual, ("clave", campo[1]), re.sub(r"^clave\s*[:=]?\s*", "", dos[2], flags=re.IGNORECASE))
                valor = dos[1]
            _poner(actual, campo, valor)
            continue
        if campo and campo[0] in ("nombre", "cuit"):
            if campo[0] == "nombre" and (not actual or actual["nombre"]):
                actual = abrir(n)
            linea = rotulo[2].strip()
            if campo[0] == "nombre" and not _CUIT.search(linea):
                _poner(actual, campo, linea)
                continue

        hallado = _CUIT.search(linea)
        if hallado:
            antes = re.sub(r"[\s,;|:(/–-]*(?:c\.?u\.?i\.?t\.?)?[\s,;|:(/–-]*$", "", linea[:hallado.start()], flags=re.IGNORECASE).strip()
            resto = linea[hallado.end():].strip(" ,;|:)/–-\t")
            if not actual or actual["cuit"]:
                actual = abrir(n)
            _poner(actual, ("cuit", None), hallado[0])
            if not antes and not actual["nombre"]:
                # El CUIT adelante y el nombre después.
                antes = re.split(r"[,;|\t]", resto)[0].strip()
                lugar = _JURISDICCION.search(normalizar(antes))
                if lugar:
                    antes = antes[:lugar.start()].strip()
                resto = resto[len(antes):]
            if antes:
                _poner(actual, ("nombre", None), antes)
            plano = normalizar(resto)
            actual["categoria"] = _categoria(plano) or actual["categoria"]
            _poner_jurisdicciones(actual, plano)
            continue

        plano = normalizar(linea)
        if campo and campo[0] == "cuit":
            actual = actual if actual and not actual["cuit"] else abrir(n)
            _poner(actual, campo, linea)
        elif actual and actual["nombre"] and _poner_jurisdicciones(actual, plano):
            pass
        elif actual and _categoria(plano) and len(plano) < 30:
            actual["categoria"] = _categoria(plano)
        elif not actual or not actual["nombre"]:
            actual = actual or abrir(n)
            _poner(actual, ("nombre", None), linea.rstrip(" ,;:"))
        elif re.search(r"\b(clave|contrasena)\b", plano):
            avisos.append(f"Renglón {n}: la clave va con dos puntos y el sitio, por ejemplo «Clave AGIP: …».")
        else:
            avisos.append(f"Renglón {n}: no se entendió «{linea[:60]}».")
    return clientes, avisos


def _del_config(texto: str) -> list[dict]:
    """El config.json de la app de escritorio, para quien ya lo tiene armado."""
    try:
        entradas = [(nombre, dict(c)) for nombre, c in json.loads(texto)["clientes"].items()]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ArchivoInvalido("No se entendió el archivo. Tiene que ser un Excel, un CSV o un texto.") from None
    clientes = []
    for nombre, datos in entradas:
        c = _nuevo(nombre)
        cuentas = {s: datos.get(s) or {} for s in SISTEMAS}
        _poner(c, ("nombre", None), nombre)
        _poner(c, ("cuit", None), cuentas["agip"].get("cuit_representado") or cuentas["arca"].get("cuit_representado") or cuentas["arba"].get("cuit"))
        c["categoria"] = _categoria(datos.get("categoria") or "")
        for j in datos.get("jurisdicciones") or []:
            if j.get("codigo") in JURISDICCIONES:
                c["jurisdicciones"][j["codigo"]] = {"coeficiente": float(j.get("coeficiente") or 0), "alicuota": float(j.get("alicuota") or 0)}
        for s, cuenta in cuentas.items():
            if cuenta.get("clave"):
                c["claves"][s] = {"usuario": str(cuenta.get("cuit_login") or cuenta.get("cuit") or ""), "clave": str(cuenta["clave"])}
        clientes.append(c)
    return clientes


# --- Entrada -----------------------------------------------------------------------------


def _sumar(a: dict, b: dict) -> None:
    """Pasa a `a` lo que trae `b`, que es del mismo cliente."""
    for campo in ("nombre", "cuit", "categoria"):
        a[campo] = a[campo] or b[campo]
    a["sirtac"] = b["sirtac"] if a["sirtac"] is None else a["sirtac"]
    for campo in ("jurisdicciones", "claves"):
        for clave, datos in b[campo].items():
            a[campo].setdefault(clave, {}).update(datos)
    a["avisos"] += b["avisos"]


def _juntar(clientes: list[dict]) -> list[dict]:
    salida: list[dict] = []
    for c in clientes:
        igual = next((x for x in salida if c["cuit"] and x["cuit"] == c["cuit"]), None)
        if igual:
            _sumar(igual, c)
        else:
            salida.append(c)
    return salida


def leer(nombre: str, contenido: bytes | None, texto: str = "") -> tuple[list[dict], list[str]]:
    """Los clientes que trae el archivo o el texto, y lo que no se entendió."""
    if contenido is not None:
        if contenido.lstrip(b"\xef\xbb\xbf \r\n\t")[:1] == b"{":
            return _juntar(_del_config(contenido.decode("utf-8-sig", "replace"))), []
        if contenido[:5] == b"%PDF-":
            raise ArchivoInvalido("Es un PDF. Tiene que ser un Excel, un CSV o un texto.")
        try:
            hojas = _libro(nombre, contenido)
        except (BadZipFile, KeyError, ValueError, OSError, csv.Error):
            raise ArchivoInvalido("No se pudo abrir el archivo. Tiene que ser un Excel, un CSV o un texto.") from None
        for filas in hojas.values():
            inicio = _encabezado(filas)
            if inicio is not None:
                clientes, avisos = _de_planilla(filas, inicio)
                if not clientes:
                    raise ArchivoInvalido("La planilla está vacía: completá una fila por cliente.")
                # Las demás provincias van en otra hoja del modelo, una por fila.
                otras = hojas.get(OTRAS, [])
                if filas is not otras and (inicio := _encabezado(otras)) is not None:
                    mas, dudas = _de_planilla(otras, inicio)
                    for c in mas:
                        c["renglon"] = f"Hoja «{OTRAS}», {c['renglon'].lower()}"
                    clientes, avisos = clientes + mas, avisos + dudas
                return _juntar(clientes), avisos
        if contenido[:4] == b"PK\x03\x04" or contenido[:4] == b"\xd0\xcf\x11\xe0":
            raise ArchivoInvalido("No se encontraron las columnas Nombre y CUIT. Podés bajar el Excel modelo y completarlo.")
        texto = _texto(contenido) if b"\x00" not in contenido else contenido.decode("utf-16", "replace")
    texto = texto.strip("﻿\r\n ")
    if texto.startswith("{"):
        return _juntar(_del_config(texto)), []
    # Lo copiado de una planilla llega separado por tabulaciones.
    for separador in "\t;|,":
        if separador in texto.split("\n", 1)[0]:
            filas = list(csv.reader(io.StringIO(texto), delimiter=separador))
            if _encabezado(filas[:1]) == 0:
                clientes, avisos = _de_planilla(filas, 0)
                return _juntar(clientes), avisos
    clientes, avisos = _de_texto(texto)
    return _juntar(clientes), avisos


def _n(valor: float) -> str:
    return f"{valor:.6f}".rstrip("0").rstrip(".").replace(".", ",")


def combinar(traido: dict, guardados: list[dict]) -> tuple[dict | None, dict, list[str]]:
    """(el cliente ya guardado, cómo quedaría, avisos). Lo que el archivo no trae no se toca."""
    nombre = normalizar(traido["nombre"])
    previo = next((g for g in guardados if g["cuit"] == traido["cuit"]), None) if traido["cuit"] else \
        next((g for g in guardados if nombre and normalizar(g["nombre"]) == nombre), None)
    avisos = list(traido["avisos"])
    anteriores = {j["codigo"]: j for j in previo["jurisdicciones"]} if previo else {}
    con_coeficiente = {k: v for k, v in traido["jurisdicciones"].items() if "coeficiente" in v}
    if con_coeficiente:
        filas = []
        for codigo, j in sorted(con_coeficiente.items()):
            alicuota = j.get("alicuota")
            if alicuota is None and codigo in anteriores:
                alicuota = anteriores[codigo]["alicuota"]
            if alicuota is None:
                alicuota = ALICUOTA_HABITUAL.get(codigo, 0.0)
                avisos.append(f"Sin alícuota de {JURISDICCIONES[codigo]}: queda en {_n(alicuota)} %.")
            # Una jurisdicción nueva sigue siéndolo hasta que el archivo le traiga un coeficiente.
            sigue = j.get("nueva") or anteriores.get(codigo, {}).get("nueva") and not j["coeficiente"]
            filas.append({"codigo": codigo, "coeficiente": j["coeficiente"], "alicuota": alicuota}
                         | ({"nueva": True, "alta": anteriores.get(codigo, {}).get("alta")} if sigue else {})
                         | {k: v for k, v in anteriores.get(codigo, {}).items() if k == "variables"})
    else:
        base = anteriores or {c: {"codigo": c, "coeficiente": 0.0, "alicuota": a} for c, a in ALICUOTA_HABITUAL.items()}
        filas = [{**j, **{k: v for k, v in traido["jurisdicciones"].get(c, {}).items() if k == "alicuota"}} for c, j in sorted(base.items())]
    # 0,03 en una columna de porcentaje es 0,03 %: casi seguro quisieron poner 3.
    avisos += [f"{JURISDICCIONES[j['codigo']]}: la alícuota quedaría en {_n(j['alicuota'])} %. Si es el {_n(j['alicuota'] * 100)} %, poné {_n(j['alicuota'] * 100)}."
               for j in filas if 0 < j["alicuota"] < 0.1]
    suma = round(sum(j["coeficiente"] for j in filas), 6)
    if filas and all(j.get("nueva") for j in filas):
        pass  # Todas recién abiertas: todavía no hay coeficientes.
    elif not suma:
        avisos.append("Faltan los coeficientes.")
    elif suma != 1:
        avisos.append(f"Los coeficientes suman {_n(suma)} y tienen que sumar 1.")
    return previo, {
        "nombre": traido["nombre"] or (previo["nombre"] if previo else ""),
        "cuit": traido["cuit"] or (previo["cuit"] if previo else ""),
        "categoria": traido["categoria"] or (previo.get("categoria", "ri") if previo else "ri"),
        "sirtac": bool(previo and previo.get("sirtac")) if traido.get("sirtac") is None else traido["sirtac"],
        "jurisdicciones": filas,
    }, avisos


def diferencias(previo: dict, datos: dict) -> list[str]:
    cambios = []
    if previo["nombre"] != datos["nombre"]:
        cambios.append(f"Nombre: antes «{previo['nombre']}»")
    if previo.get("categoria", "ri") != datos["categoria"]:
        cambios.append("Pasa a " + ("Monotributista" if datos["categoria"] == "mono" else "Responsable Inscripto"))
    if bool(previo.get("sirtac")) != datos["sirtac"]:
        cambios.append("Pasa a tener SIRTAC" if datos["sirtac"] else "Deja de tener SIRTAC")
    antes, ahora = ({j["codigo"]: j for j in d["jurisdicciones"]} for d in (previo, datos))
    for codigo in sorted(antes.keys() | ahora.keys()):
        nombre = JURISDICCIONES[codigo]
        if codigo not in ahora:
            cambios.append(f"Se quita {nombre}")
        elif codigo not in antes:
            cambios.append(f"Se agrega {nombre}")
        else:
            if bool(antes[codigo].get("nueva")) != bool(ahora[codigo].get("nueva")):
                cambios.append(f"{nombre}: {'pasa a ser nueva' if ahora[codigo].get('nueva') else 'deja de ser nueva'}")
            for campo, rotulo in (("coeficiente", "coeficiente"), ("alicuota", "alícuota")):
                if abs(antes[codigo][campo] - ahora[codigo][campo]) > 1e-9:
                    cambios.append(f"{nombre}, {rotulo}: {_n(antes[codigo][campo])} → {_n(ahora[codigo][campo])}")
    return cambios


# --- Excel modelo ------------------------------------------------------------------------

OTRAS = "Otras jurisdicciones"
_FILAS = 1000  # Hasta dónde llegan los formatos y las listas.
_AYUDA = (
    "1. Completá la hoja «Clientes», una fila por cliente. Solo hacen falta las columnas azules.",
    "2. El nombre va igual que en Xubio. Los coeficientes de cada cliente suman 1. La alícuota va sin el signo: 3 para el 3 %.",
    "3. Verde: las claves que usan los bots. El usuario es el CUIT con el que se entra al sitio. Si las dejás vacías, se cargan después en la página.",
    f"4. Si tiene otra provincia, va en la hoja «{OTRAS}», con el CUIT del cliente.",
    "5. Subilo en Clientes, «Cargar varios con Excel»: primero muestra qué leyó y después guarda. Si trae claves, borrá el archivo al terminar.",
)
_AZUL, _VERDE, _GRIS = "1D4ED8", "15803D", "64748B"
# Datos inventados: la hoja «Ejemplo» no se carga.
_EJEMPLO = [
    {"nombre": "EMPRESA EJEMPLO SRL", "cuit": "30712345671", "sirtac": True,
     "jurisdicciones": [{"codigo": 901, "coeficiente": 0.6, "alicuota": 3}, {"codigo": 902, "coeficiente": 0.4, "alicuota": 1.5}],
     "claves": {s: {"usuario": "20123456786", "clave": f"clave-de-{s}"} for s in SISTEMAS}},
    {"nombre": "OTRA EMPRESA SA", "cuit": "30500000011", "jurisdicciones": [{"codigo": 901, "coeficiente": 1, "alicuota": 3}],
     "claves": {s: {"usuario": "27123456780", "clave": f"clave-de-{s}"} for s in ("agip", "arca")}},
]


def _con_guiones(cuit: str) -> str:
    return f"{cuit[:2]}-{cuit[2:10]}-{cuit[10:]}" if len(cuit) == 11 and cuit.isdigit() else cuit


def _titulos(hoja, congelar: str, color=lambda titulo: _AZUL) -> None:
    hoja.row_dimensions[1].height = 36
    hoja.freeze_panes = congelar
    for celda in hoja[1]:
        if celda.value:
            celda.font = Font(bold=True, color="FFFFFF")
            celda.fill = PatternFill("solid", fgColor=color(celda.value))
            celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _color(titulo: str) -> str:
    """Azul, lo que hace falta; verde, las claves; gris, lo que casi nunca se toca."""
    return _VERDE if titulo.split()[0].lower() in SISTEMAS else _GRIS if titulo in ("Categoría", "SIRTAC") else _AZUL


def _lista(hoja, columna: str, formula: str) -> None:
    lista = DataValidation(type="list", formula1=formula, allow_blank=True)
    lista.add(f"{columna}2:{columna}{_FILAS}")
    hoja.add_data_validation(lista)


def _avisar(hoja, columna: str, formula: str, texto: str) -> None:
    """Excel avisa al escribir algo que parece un error, pero deja seguir."""
    regla = DataValidation(type="custom", formula1=formula.format(c=f"{columna}2"), allow_blank=True, errorStyle="warning",
                           errorTitle="Fijate", error=texto, showErrorMessage=True)
    regla.add(f"{columna}2:{columna}{_FILAS}")
    hoja.add_data_validation(regla)


def _avisar_numeros(hoja, coeficiente: str, alicuota: str) -> None:
    _avisar(hoja, coeficiente, 'OR({c}="Nueva",AND(ISNUMBER({c}),{c}>=0,{c}<=1))', "El coeficiente va de 0 a 1. Por ejemplo: 0,6")
    _avisar(hoja, alicuota, "AND(ISNUMBER({c}),OR({c}=0,{c}>=0.1))", "Para el 3 % poné 3, sin el signo.")


def _hoja_clientes(hoja, clientes: list[dict], codigos: list[int], filas: int) -> None:
    titulos = ["Nombre", "CUIT"]
    for codigo in codigos:
        titulos += [f"{JURISDICCIONES[codigo]} coeficiente", f"{JURISDICCIONES[codigo]} alícuota %"]
    for s in SISTEMAS:
        titulos += [f"{s.upper()} usuario", f"{s.upper()} clave"]
    titulos += ["Categoría", "SIRTAC"]
    hoja.append(titulos)
    for c in clientes:
        por_codigo = {j["codigo"]: j for j in c["jurisdicciones"]}
        fila = [c["nombre"], _con_guiones(c["cuit"])]
        for codigo in codigos:
            j = por_codigo.get(codigo, {})
            fila += ["Nueva" if j.get("nueva") else j.get("coeficiente"), j.get("alicuota")]
        for s in SISTEMAS:
            cuenta = (c.get("claves") or {}).get(s, {})
            fila += [_con_guiones(cuenta.get("usuario") or "") or None, cuenta.get("clave")]
        fila += ["Monotributista" if c.get("categoria") == "mono" else "Responsable Inscripto", "Sí" if c.get("sirtac") else "No"]
        hoja.append(fila)
        for celda in hoja[hoja.max_row]:
            if isinstance(celda.value, str):
                celda.data_type = "s"  # Un nombre que empieza con «=» no es una fórmula.
    _titulos(hoja, "B2", _color)
    anchos = {"Nombre": 36, "CUIT": 16, "Categoría": 22, "SIRTAC": 9}
    for i, titulo in enumerate(titulos, 1):
        letra = get_column_letter(i)
        hoja.column_dimensions[letra].width = anchos.get(titulo) or (13 if "coeficiente" in titulo or "%" in titulo else 16)
        formato = "0.0000" if titulo.endswith("coeficiente") else "0.00" if titulo.endswith("%") else "@"
        for n in range(2, max(hoja.max_row, filas) + 1):
            hoja.cell(n, i).number_format = formato
        if titulo.endswith("coeficiente"):
            _avisar_numeros(hoja, letra, get_column_letter(i + 1))
    _lista(hoja, get_column_letter(len(titulos) - 1), '"Responsable Inscripto,Monotributista"')
    _lista(hoja, get_column_letter(len(titulos)), '"Sí,No"')


def modelo(clientes: list[dict]) -> bytes:
    """La planilla para completar. Viene con los clientes ya cargados y sus usuarios, sin claves."""
    codigos = sorted({901, 902} | {j["codigo"] for c in clientes for j in c["jurisdicciones"]})
    libro = openpyxl.Workbook()
    hoja = libro.active
    hoja.title = "Clientes"
    _hoja_clientes(hoja, clientes, codigos, _FILAS)
    otras = libro.create_sheet(OTRAS)
    otras.append(["CUIT", "Jurisdicción", "Coeficiente", "Alícuota %"])
    _titulos(otras, "A2")
    for letra, ancho, formato in (("A", 17, "@"), ("B", 24, "@"), ("C", 14, "0.0000"), ("D", 14, "0.00")):
        otras.column_dimensions[letra].width = ancho
        for n in range(2, _FILAS + 1):
            otras[f"{letra}{n}"].number_format = formato
    _avisar_numeros(otras, "C", "D")
    ejemplo = libro.create_sheet("Ejemplo")
    _hoja_clientes(ejemplo, _EJEMPLO, [901, 902], 3)
    for n, texto in enumerate(_AYUDA, 6):
        ejemplo[f"A{n}"] = texto
    # Los nombres de la lista desplegable de provincias, a un costado y ocultos.
    for n, nombre in enumerate(JURISDICCIONES.values(), 1):
        ejemplo[f"Z{n}"] = nombre
    ejemplo.column_dimensions["Z"].hidden = True
    _lista(otras, "B", f"'{ejemplo.title}'!$Z$1:$Z${len(JURISDICCIONES)}")
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()
