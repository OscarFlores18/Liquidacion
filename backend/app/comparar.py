"""Compara la liquidación con un FO 04-03 ya hecho: qué da distinto y por qué.

`probar` hace lo mismo sin ninguna liquidación: arma la hoja «Liq» solo con los datos de ese Excel.
"""

from __future__ import annotations

import copy
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal

from openpyxl.utils import get_column_letter

from . import almacen, borrador, calculo, excel
from .hoja_liq import COLUMNA_VARIABLE
from .calculo import CENTAVO, CERO, JURISDICCIONES, dec, pesos
from .lectores import ArchivoInvalido, Lectura, _hojas, con_variable, leer, normalizar, numero, sin_variable

_TIPOS = {"retencion": "Retenciones", "percepcion": "Percepciones", "recaudacion": "Recaudación bancaria"}
_ORGANISMO = {901: "AGIP", 902: "ARBA", "IVA": "ARCA"}


def _solo_en_uno(a: list[dict], b: list[dict], clave) -> tuple[list[dict], list[dict]]:
    quedan = Counter(clave(x) for x in b)
    solo_a = []
    for x in a:
        if quedan[clave(x)] > 0:
            quedan[clave(x)] -= 1
        else:
            solo_a.append(x)
    solo_b = []
    for x in b:
        if quedan[clave(x)] > 0:
            quedan[clave(x)] -= 1
            solo_b.append(x)
    return solo_a, solo_b


def _tomados(liq: dict, impuesto, tipo: str) -> list[dict]:
    clases = calculo.presentes(liq["movimientos"])
    return [m for m in liq["movimientos"] if m["impuesto"] == impuesto and m["tipo"] == tipo and calculo.se_toma(m, clases)]


def _renglon(x: dict) -> dict:
    """Un comprobante o un movimiento, para mostrar."""
    return {"fecha": x["fecha"], "nombre": x["nombre"], "cuit": x["cuit"], "numero": x["numero"], "importe": x.get("importe", x.get("total"))}


def _cuantos(n: int) -> str:
    return "1 registro" if n == 1 else f"{n} registros"


def _errores_de_la_planilla(filas: list[list]) -> list[str]:
    """Lo que está mal en el Excel mismo: fórmulas rotas y asientos que no cierran."""
    errores = []
    completas, filas = filas, sin_variable(filas)
    rotas = [f"{chr(65 + c)}{i}" for i, f in enumerate(completas, 1) for c, v in enumerate(f[:26]) if isinstance(v, str) and re.match(r"#(REF|DIV|VALUE|NAME|N/A|¡|¿)", v)]
    if rotas:
        errores.append(f"Hay fórmulas rotas (#REF! o parecido) en {', '.join(rotas[:8])}.")
    titulo = "IIBB"  # va primero, y en la planilla del estudio no siempre tiene el título puesto
    for f in filas:
        for v in f[7:8]:
            if normalizar(v).startswith("asiento"):
                titulo = "IVA" if "iva" in normalizar(v).split() else "IIBB"
        if titulo and len(f) > 12 and normalizar(f[9]) == "total":
            debe, haber = numero(f[11]), numero(f[12])
            if debe is not None and haber is not None and abs(debe - haber) > 0.05:
                errores.append(f"El asiento de {titulo} no balancea: suma {pesos(dec(debe))} en el debe y {pesos(dec(haber))} en el haber.")
            titulo = ""
    return errores


def _resultados_de_la_planilla(filas: list[list]) -> dict:
    """Lo que dicen las celdas de resultado: {("pagar", 901): …, "iva": …}."""
    salida: dict = {}
    en_saldo = False
    for f in sin_variable(filas):
        m = re.match(r"(9[0-2]\d)\b", normalizar(f[0]) if f else "")
        if m and len(f) > 13 and isinstance(f[1], (int, float)):
            salida["pagar", int(m[1])], salida["favor", int(m[1])] = numero(f[12]), numero(f[13])
        if len(f) > 4:
            en_saldo = en_saldo or normalizar(f[1]).startswith("saldo final")
            if en_saldo and normalizar(f[1]) == "total":
                salida["iva"] = numero(f[4])
                en_saldo = False
    return salida


def _hoja_liq(nombre: str, contenido: bytes) -> list[list]:
    return next(f for h, f in _hojas(nombre, contenido).items() if re.match(r"liq\b", normalizar(h)))


def _no_dan(resultado: dict, escrito: dict) -> list[str]:
    """Las celdas de resultado del Excel que no dan la cuenta, hecha con sus propios datos."""
    distintos = []
    for f in resultado["iibb"]["filas"]:
        for que, campo in (("pagar", "a_pagar"), ("favor", "a_favor")):
            valor = escrito.get((que, f["codigo"]))
            if valor is not None and abs(abs(valor) - float(f[campo])) > 0.05:
                distintos.append(f"{f['nombre']}, {'a pagar' if que == 'pagar' else 'a favor'}: la celda dice {pesos(dec(abs(valor)))} y con esos datos da {pesos(f[campo])}.")
    if escrito.get("iva") is not None:
        iva = resultado["iva"]
        total = iva["saldo_tecnico"] + iva["saldo_libre"] - iva["a_pagar"]
        if abs(dec(escrito["iva"]) - total) > Decimal("0.05"):
            distintos.append(f"Saldo de IVA: la celda dice {pesos(dec(escrito['iva']))} y con esos datos da {pesos(total)}.")
    return distintos


def _tiene_variable(hoja: borrador.Hoja) -> bool:
    titulo = hoja.celdas.get((13, COLUMNA_VARIABLE))
    return bool(titulo and titulo.valor == "VARIABLE")


def _rotulo(hoja: borrador.Hoja, f: int, c: int) -> str:
    """Qué es un recuadro, dicho con los títulos de su fila y su columna."""
    def texto(fila: int, col: int) -> str:
        x = hoja.celdas.get((fila, col))
        return x.valor.strip() if x and isinstance(x.valor, str) and not x.valor.startswith("=") else ""
    if 14 <= f <= 40:
        fila = "Transporte automotor" if f == 15 else "Total" if f == 40 else texto(f, 1)
        return " · ".join(t for t in (fila, texto(13, c)) if t)
    desde = 8 if c >= 8 else 1
    izquierda = [t for t in (texto(f, x) for x in range(desde, c)) if t and not re.fullmatch(r"[\d,]+", t)]
    arriba = {4: "Total Neto", 5: "IVA", 6: "Total Bruto"}.get(c) if 45 <= f <= 52 and c < 8 else {12: "Debe", 13: "Haber"}.get(c - _tiene_variable(hoja)) if f > 44 else None
    bloque = "" if izquierda or c >= 8 else next((t for t in (texto(x, 2) for x in range(f, 43, -1)) if t), "")
    alicuota = hoja.celdas.get((f, 3)) if 45 <= f <= 50 and c in (4, 5, 6) else None
    tasa = f"{alicuota.valor * 100:g}%".replace(".", ",") if alicuota and isinstance(alicuota.valor, float) else ""
    return " · ".join(t for t in (bloque, *izquierda[-2:], tasa, arriba) if t)


_TOLERANCIA = {"coef": 0.00005, "pct": 0.00005, "gral": 0.0000005}


def lado_a_lado(liq: dict, filas: list[list]) -> dict:
    """La hoja «Liq» de la página y la del Excel, recuadro por recuadro."""
    libro = excel.libro_para_ver(liq)
    mia = libro[0]
    # Si uno solo de los dos trae la columna VARIABLE, se acomoda el Excel para comparar cada columna con la suya.
    if not _tiene_variable(mia):
        filas = sin_variable(filas)
    elif not con_variable(filas):
        filas = [[*f[:9], None, *f[9:]] for f in filas]
    calculadora = borrador.Calculadora(libro)
    alto, ancho = mia.alto, len(mia.anchos)
    tapadas = {(f + i, c + j) for (f, c), x in mia.celdas.items() for i in range(x.filas) for j in range(x.columnas) if i or j}
    suya = borrador.Hoja(mia.nombre, mia.anchos, mia.letra)
    suya.filas_ocultas, suya.marcos = mia.filas_ocultas, mia.marcos
    diferencias, iguales = [], 0
    for f in range(1, alto + 1):
        for c in range(1, ancho + 1):
            if (f, c) in tapadas:
                continue
            x = mia.celdas.get((f, c))
            valor = filas[f - 1][c - 1] if f <= len(filas) and c <= len(filas[f - 1]) else None
            valor = valor.date() if isinstance(valor, datetime) else valor if valor != "" else None
            if x is None:
                if valor is None:
                    continue
                # Lo que está solo en el Excel se ve del otro lado como un recuadro vacío.
                x = mia.celdas[f, c] = borrador.Celda(None, "", "fecha" if isinstance(valor, date) else "dos" if isinstance(valor, (int, float)) else "")
            suya.celdas[f, c] = borrador.Celda(valor, x.estilo, x.formato, x.columnas, x.filas, texto=True)
            propio = calculadora.valor(mia.nombre, f, c)
            rota = isinstance(valor, str) and valor.startswith("#")
            # Los textos cambian de redacción de una planilla a otra: se comparan los números y las fechas.
            if rota or isinstance(propio, date) or isinstance(valor, date):
                distinta = rota or propio != valor
            elif isinstance(propio, str) or isinstance(valor, str):
                continue
            elif propio is None and valor is None:
                continue
            else:
                distinta = abs((propio or 0) - (valor or 0)) > _TOLERANCIA.get(x.formato, 0.005)
            if not distinta:
                iguales += 1
                continue
            if f in mia.filas_ocultas:
                if rota or f > 38 or c == 8:  # una alícuota sola, sin base, no cambia nada
                    continue
                mia.filas_ocultas.discard(f)  # un dato que no coincide no puede quedar escondido
            diferencias.append({"ref": f"{get_column_letter(c)}{f}", "titulo": _rotulo(mia, f, c), "pagina": propio, "excel": valor, "formato": x.formato})
    # Las dos con las mismas columnas, para que cada recuadro quede a la misma altura.
    borrador.pintar([suya])
    mia.anchos = suya.anchos = [max(a, b) for a, b in zip(mia.anchos, suya.anchos)]
    pagina = borrador.pintar(libro, 1)[0]
    suya.anchos = mia.anchos
    return {"pagina": pagina, "excel": borrador.pintar([suya])[0], "diferencias": diferencias, "iguales": iguales}


def _sin_papel(lectura: Lectura) -> dict:
    if not lectura.papel:
        raise ArchivoInvalido("Ese archivo no es un FO 04-03: no tiene la hoja «Liq».")
    return lectura.papel


def solo_del_archivo(nombre: str, lectura: Lectura) -> dict:
    """Una liquidación armada nada más que con lo que trae el Excel. No se guarda."""
    papel = _sin_papel(lectura)
    cliente = {"nombre": papel["cliente"] or papel["cuit"] or "Sin nombre", "cuit": papel["cuit"] or "0" * 11, "jurisdicciones": []}
    return almacen.aplicar_papel(almacen.incorporar(almacen.nueva("", cliente, papel["periodo"]), nombre, lectura), papel)


def probar(nombre: str, contenido: bytes, lectura: Lectura) -> dict:
    """Arma la «Liq» desde cero con las ventas, compras y percepciones del Excel, y la pone al lado de la suya."""
    liq = solo_del_archivo(nombre, lectura)
    r = calculo.calcular(liq)
    filas = _hoja_liq(nombre, contenido)
    # El archivo que se bajaría: se arma y se vuelve a leer. Tiene que dar lo mismo.
    releido = calculo.calcular(solo_del_archivo("armado.xlsx", leer("armado.xlsx", excel.generar(liq))))
    return {
        "archivo": nombre, "causas": [], "resultados": [], "manual": None, "mismas_cuentas": True, "cuentas_comprobadas": True,
        "errores_excel": _no_dan(r, _resultados_de_la_planilla(filas)) + lectura.avisos + _errores_de_la_planilla(filas),
        "hojas": lado_a_lado(liq, filas),
        "prueba": {
            "cliente": liq["cliente"], "cuit": liq["cuit"], "periodo": liq["periodo"],
            "ventas": len(lectura.ventas), "compras": len(lectura.compras), "movimientos": sum(m["origen"] == "organismo" for m in lectura.movimientos),
            "archivo_ok": all(r[k] == releido[k] for k in ("base", "iibb", "iva")),
        },
    }


def comparar(liq: dict, nombre: str, contenido: bytes, lectura: Lectura) -> dict:
    papel = _sin_papel(lectura)
    if papel["cuit"] and papel["cuit"] != liq["cuit"]:
        raise ArchivoInvalido(f"El Excel es de otro CUIT ({papel['cuit']}).")
    if papel["periodo"] != liq["periodo"]:
        raise ArchivoInvalido(f"El Excel es de otro mes ({papel['periodo'][5:]}/{papel['periodo'][:4]}).")
    otra = copy.deepcopy(liq) | {"movimientos": [], "archivos": [], "avisos": []}
    almacen.aplicar_papel(almacen.incorporar(otra, nombre, lectura), papel)
    r, x = calculo.calcular(liq), calculo.calcular(otra)

    causas: list[dict] = []

    def causa(titulo: str, pagina, excel, motivo: str, tipo: str, solo_pagina=(), solo_excel=(), manual: bool = False):
        causas.append({"titulo": titulo, "pagina": pagina, "excel": excel, "motivo": motivo, "formato": tipo, "manual": manual,
                       "solo_pagina": [_renglon(m) for m in solo_pagina], "solo_excel": [_renglon(m) for m in solo_excel]})

    # --- Comprobantes
    for libro, titulo in (("ventas", "Ventas"), ("compras", "Compras")):
        a, b = liq["comprobantes"][libro], otra["comprobantes"][libro]
        solo_a, solo_b = _solo_en_uno(a, b, lambda c: (c["cuit"], re.sub(r"\D", "", c["numero"]), round(float(c["total"]), 2)))
        # El mismo comprobante con otro punto de venta: cambió el número en Xubio, no la plata.
        mismo = lambda c: (c["cuit"], round(float(c["total"]), 2))  # noqa: E731
        quedan_a, quedan_b = _solo_en_uno(solo_a, solo_b, mismo)
        if solo_a and not quedan_a and not quedan_b:
            cambios = "; ".join(f"{c['nombre']}: {c['numero']} en la página y {next(o['numero'] for o in solo_b if mismo(o) == mismo(c))} en el Excel" for c in solo_a[:5])
            causa(f"{titulo} (Xubio): cambió el número de {len(solo_a)} comprobante{'s' if len(solo_a) > 1 else ''}", r[libro]["neto"], x[libro]["neto"],
                  f"{cambios}. El importe es el mismo, así que no cambia el resultado.", "importe")
        elif solo_a or solo_b:
            causa(f"{titulo} (Xubio)", r[libro]["neto"], x[libro]["neto"],
                  f"La página tiene {len(a)} comprobantes y tu Excel {len(b)}. Hay {len(solo_a)} que están solo en la página y {len(solo_b)} solo en el Excel.",
                  "importe", solo_a, solo_b)

    # --- Retenciones y percepciones
    cruces = {c["titulo"]: c for c in r["cruces"]}
    for impuesto in sorted({int(j["codigo"]) for j in liq["jurisdicciones"] + otra["jurisdicciones"]}) + ["IVA"]:
        for tipo, rotulo in _TIPOS.items():
            a, b = _tomados(liq, impuesto, tipo), _tomados(otra, impuesto, tipo)
            total_a, total_b = (sum((dec(m["importe"]) for m in y), CERO) for y in (a, b))
            if abs(total_a - total_b) <= CENTAVO:
                continue
            solo_a, solo_b = _solo_en_uno(a, b, lambda m: (m["cuit"], round(float(m["importe"]), 2)))
            organismo = _ORGANISMO.get(impuesto, "el organismo")
            partes = []
            if solo_a:
                partes.append(f"{organismo} hoy informa {_cuantos(len(a))} y tu Excel tiene {len(b)}: le faltan {len(solo_a)}, "
                              f"por {pesos(sum((dec(m['importe']) for m in solo_a), CERO))}.")
            if solo_b:
                partes.append(f"En tu Excel hay {len(solo_b)} que {organismo} no informa, por {pesos(sum((dec(m['importe']) for m in solo_b), CERO))}.")
            if solo_a and not solo_b:
                partes.append("Los agentes presentan sus declaraciones después de fin de mes, así que lo más probable es que el Excel se haya armado antes de que figuraran.")
            titulo_cruce = next((t for i, p, t in calculo.CRUCES if i == impuesto and p == tipo), "")
            cruce = cruces.get(titulo_cruce)
            if cruce and abs(cruce["total_xubio"] - total_a) <= CENTAVO:
                partes.append(f"Lo que está en la página coincide con lo contabilizado en Xubio ({pesos(total_a)}).")
            causa(f"{rotulo} de {'IVA' if impuesto == 'IVA' else JURISDICCIONES[impuesto]}", total_a, total_b, " ".join(partes), "importe", solo_a, solo_b)

    # --- Lo que se carga a mano
    def a_mano(titulo: str, pagina, excel, tipo: str = "importe"):
        if abs(dec(pagina) - dec(excel)) > Decimal("0.000001"):
            causa(titulo, dec(pagina), dec(excel), "Es un dato que se carga a mano y no es el mismo en los dos.", tipo, manual=True)

    ja, jb = ({int(j["codigo"]): j for j in y["jurisdicciones"]} for y in (liq, otra))
    for codigo in sorted(ja.keys() | jb.keys()):
        for campo, rotulo, tipo in (("coeficiente", "Coeficiente", "coef"), ("alicuota", "Alícuota %", "coef"),
                                    ("ajuste_base", "Ajuste de base", "importe"), ("saldo_anterior", "Saldo a favor anterior", "importe")):
            a_mano(f"{rotulo} de {JURISDICCIONES[codigo]}", ja.get(codigo, {}).get(campo), jb.get(codigo, {}).get(campo), tipo)
    a_mano("Base de transporte", liq["transporte"]["base"], otra["transporte"]["base"])
    for campo, rotulo in (("ajuste_cf", "Ajuste de crédito fiscal"), ("saldo_tecnico", "IVA: saldo anterior I párrafo"),
                          ("saldo_libre", "IVA: saldo anterior II párrafo"), ("compensaciones", "IVA: compensaciones")):
        a_mano(rotulo, liq["iva"].get(campo), otra["iva"].get(campo))

    # --- Resultados
    fa, fb = ({f["codigo"]: f for f in y["iibb"]["filas"]} for y in (r, x))
    resultados = [("Base imponible", r["base"], x["base"])]
    for codigo in sorted(fa.keys() | fb.keys()):
        for campo, rotulo in (("impuesto", "Impuesto"), ("a_pagar", "A pagar"), ("a_favor", "A favor")):
            resultados.append((f"{JURISDICCIONES[codigo]}: {rotulo.lower()}", fa.get(codigo, {}).get(campo, CERO), fb.get(codigo, {}).get(campo, CERO)))
    for campo, rotulo in (("debito", "IVA: débito fiscal"), ("credito", "IVA: crédito fiscal"), ("a_pagar", "IVA a pagar")):
        resultados.append((rotulo, r["iva"][campo], x["iva"][campo]))
    for campo, rotulo in (("saldo_tecnico", "IVA a favor, I párrafo"), ("saldo_libre", "IVA a favor, II párrafo")):
        if r["iva"][campo] or x["iva"][campo]:
            resultados.append((rotulo, r["iva"][campo], x["iva"][campo]))

    # ¿Las cuentas son las mismas? Con los datos del Excel, la página tiene que dar lo que dicen sus celdas.
    filas = _hoja_liq(nombre, contenido)
    escrito = _resultados_de_la_planilla(filas)
    distintos = _no_dan(x, escrito)
    return {
        "archivo": nombre, "causas": causas, "mismas_cuentas": not distintos, "cuentas_comprobadas": bool(escrito),
        "resultados": [{"titulo": t, "pagina": a, "excel": b, "igual": abs(a - b) <= CENTAVO} for t, a, b in resultados],
        "errores_excel": distintos + lectura.avisos + _errores_de_la_planilla(filas),
        "hojas": lado_a_lado(liq, filas),
        "manual": {k: otra[k] for k in ("jurisdicciones", "transporte", "iva", "vencimiento")},
    }
