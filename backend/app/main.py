"""API de la liquidación de IVA e IIBB. Solo atiende a esta PC (127.0.0.1)."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import almacen, calculo, credenciales, descargas, excel
from .lectores import CLASES, ArchivoInvalido, Lectura, NoHaceFalta, leer
from .lectores import cuit as limpiar_cuit

MAX_ARCHIVO = 25 * 1024 * 1024

app = FastAPI(title="Liquidación IVA e IIBB", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def solo_esta_pagina(request: Request, seguir):
    """Otra página abierta en el navegador no puede mandar cambios a esta API."""
    origen = request.headers.get("origin")
    if origen and not re.fullmatch(r"http://(localhost|127\.0\.0\.1)(:\d+)?", origen):
        return JSONResponse({"detail": "Origen no permitido."}, status_code=403)
    return await seguir(request)


@app.exception_handler(almacen.NoExiste)
async def _no_existe(_: Request, e: almacen.NoExiste):
    return JSONResponse({"detail": e.args[0]}, status_code=404)


@app.exception_handler(RequestValidationError)
@app.exception_handler(ValueError)
async def _invalido(_: Request, e: Exception):
    texto = str(e)
    if isinstance(e, (ValidationError, RequestValidationError)):
        error = e.errors()[0]
        # Los mensajes propios ya están en castellano; los de pydantic, no.
        texto = error["msg"].removeprefix("Value error, ") if error["type"] == "value_error" \
            else f"Revisá el dato «{error['loc'][-1]}»: no es válido."
    return JSONResponse({"detail": texto}, status_code=400)


# --- Modelos ---------------------------------------------------------------------------

Importe = Annotated[float, Field(ge=-1e13, le=1e13, allow_inf_nan=False)]


# Responsable Inscripto o Monotributista: cambia cuál es la base de IIBB.
Categoria = Literal["ri", "mono"]


class JurisdiccionCliente(BaseModel):
    codigo: int = Field(ge=901, le=924)
    coeficiente: float = Field(ge=0, le=1)
    alicuota: float = Field(ge=0, le=100)


class Jurisdiccion(JurisdiccionCliente):
    ajuste_base: Importe = 0
    saldo_anterior: Importe = 0


def _sin_repetidas(lista):
    if len({j.codigo for j in lista}) != len(lista):
        raise ValueError("Hay una jurisdicción repetida.")
    return lista


class Cliente(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    cuit: str
    categoria: Categoria = "ri"
    jurisdicciones: list[JurisdiccionCliente] = []

    _repetidas = field_validator("jurisdicciones")(_sin_repetidas)

    @field_validator("cuit")
    @classmethod
    def _cuit(cls, valor: str) -> str:
        limpio = limpiar_cuit(valor)
        if not limpio:
            raise ValueError("El CUIT tiene que tener 11 números.")
        suma = sum(int(d) * p for d, p in zip(limpio, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
        if (11 - suma % 11) % 11 != int(limpio[10]):
            raise ValueError("El CUIT no es válido: revisá los números.")
        return limpio


class Clave(BaseModel):
    usuario: str = Field(min_length=1, max_length=120)
    clave: str = Field(min_length=1, max_length=200)


class Nueva(BaseModel):
    cliente_id: str
    periodo: str = Field(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")


class Transporte(BaseModel):
    base: Importe = 0
    alicuota: float = Field(default=2, ge=0, le=100)


class Iva(BaseModel):
    ajuste_cf: Importe = 0
    saldo_tecnico: Importe = 0
    saldo_libre: Importe = 0
    compensaciones: Importe = 0


class Manual(BaseModel):
    """Lo que carga la persona; lo demás sale de los archivos."""

    categoria: Categoria = "ri"
    jurisdicciones: list[Jurisdiccion]
    transporte: Transporte
    iva: Iva
    vencimiento: str | None = None
    fecha_pago: str | None = None

    _repetidas = field_validator("jurisdicciones")(_sin_repetidas)

    @field_validator("vencimiento", "fecha_pago")
    @classmethod
    def _fecha(cls, valor: str | None) -> str | None:
        if not almacen.fecha_valida(valor or None):
            raise ValueError("La fecha no es válida.")
        return valor or None


class Sitios(BaseModel):
    sitios: list[str]


def _json(datos) -> Response:
    """Los importes son Decimal: salen como número, ya redondeados a centavos."""
    texto = json.dumps(datos, ensure_ascii=False, default=lambda v: float(v) if isinstance(v, Decimal) else str(v))
    return Response(texto, media_type="application/json")


def _completa(liq: dict, omitidos: list[str] | None = None) -> Response:
    """La liquidación sin el detalle de comprobantes, con su resultado y lo que falta cargar."""
    cargadas = {a["clase"]: a for a in liq["archivos"]}
    return _json({
        **{k: v for k, v in liq.items() if k not in ("comprobantes", "movimientos", "archivos")},
        "archivos": [{"clase": c, "titulo": t, "cargado": cargadas.get(c)} for c, t in CLASES.items()],
        "saldos_previos": almacen.saldos_del_mes_anterior(liq["cliente_id"], liq["periodo"]),
        "resultado": calculo.calcular(liq),
        "omitidos": omitidos or [],
    })


def _mismos_datos(a: Lectura, b: Lectura, clase: str) -> bool:
    """El mismo detalle bajado en dos formatos, por ejemplo el TXT y el Excel de ARBA."""
    def firma(x: Lectura):
        if clase in ("ventas", "compras"):
            return sorted((c["cuit"], c["numero"], c["total"]) for c in getattr(x, clase))
        return sorted((m["cuit"], m["impuesto"], m["importe"]) for m in x.movimientos if m["clase"] == clase)
    return firma(a) == firma(b)


async def _recibir(archivo: UploadFile) -> Lectura:
    contenido = await archivo.read(MAX_ARCHIVO + 1)
    if len(contenido) > MAX_ARCHIVO:
        raise ArchivoInvalido(f"{archivo.filename}: pesa más de 25 MB.")
    try:
        return leer(archivo.filename or "", contenido)
    except ArchivoInvalido as e:
        raise type(e)(f"{archivo.filename}: {e}") from e


# --- Clientes ----------------------------------------------------------------------------


def _con_claves(c: dict) -> dict:
    return {**c, "claves": {s: credenciales.estado(s, c["id"]) for s in credenciales.SISTEMAS}}


@app.get("/api/clientes")
def ver_clientes():
    return {"clientes": [_con_claves(c) for c in almacen.clientes()], "xubio": credenciales.estado(credenciales.XUBIO)}


@app.post("/api/clientes")
def crear_cliente(datos: Cliente):
    return _con_claves(almacen.guardar_cliente(datos.model_dump()))


@app.put("/api/clientes/{id_}")
def cambiar_cliente(id_: str, datos: Cliente):
    return _con_claves(almacen.guardar_cliente(datos.model_dump(), id_))


@app.delete("/api/clientes/{id_}", status_code=204)
def borrar_cliente(id_: str):
    almacen.borrar_cliente(id_)
    for sistema in credenciales.SISTEMAS:
        credenciales.borrar(sistema, id_)


@app.put("/api/clientes/{id_}/claves/{sistema}")
def guardar_clave(id_: str, sistema: str, datos: Clave):
    almacen.cliente(id_)
    if sistema not in credenciales.SISTEMAS:
        raise HTTPException(404, "No existe ese sistema.")
    credenciales.guardar(sistema, datos.usuario.strip(), datos.clave, id_)
    return credenciales.estado(sistema, id_)


@app.put("/api/xubio")
def guardar_xubio(datos: Clave):
    credenciales.guardar(credenciales.XUBIO, datos.usuario.strip(), datos.clave)
    return credenciales.estado(credenciales.XUBIO)


@app.post("/api/clientes/importar")
async def importar_clientes(archivo: Annotated[UploadFile, File()]):
    """El config.json de la app de escritorio: clientes, CUIT, coeficientes y claves."""
    try:
        lista = json.loads((await archivo.read(MAX_ARCHIVO)).decode("utf-8-sig"))["clientes"]
        entradas = [(nombre, dict(c)) for nombre, c in lista.items()]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ArchivoInvalido("No es el config.json de la app de liquidaciones.") from None
    nuevos, omitidos = 0, []
    for nombre, c in entradas:
        agip, arba, arca = (c.get(s) or {} for s in credenciales.SISTEMAS)
        try:
            datos = Cliente(
                nombre=nombre, cuit=agip.get("cuit_representado") or arca.get("cuit_representado") or arba.get("cuit") or "",
                categoria="mono" if str(c.get("categoria") or "").lower().startswith("mono") else "ri",
                jurisdicciones=[{k: j.get(k) or 0 for k in ("codigo", "coeficiente", "alicuota")} for j in c.get("jurisdicciones") or []])
        except ValueError:
            omitidos.append(nombre)
            continue
        guardado = next((x for x in almacen.clientes() if x["cuit"] == datos.cuit), None)
        if not guardado:
            guardado = almacen.guardar_cliente(datos.model_dump())
            nuevos += 1
        for sistema, cuenta in zip(credenciales.SISTEMAS, (agip, arba, arca)):
            usuario = cuenta.get("cuit_login") or cuenta.get("cuit")
            if usuario and cuenta.get("clave"):
                credenciales.guardar(sistema, usuario, cuenta["clave"], guardado["id"])
    return {"nuevos": nuevos, "total": len(entradas), "omitidos": omitidos}


# --- Liquidaciones -------------------------------------------------------------------------


@app.get("/api/liquidaciones")
def ver_liquidaciones():
    return _json(almacen.liquidaciones())


@app.post("/api/liquidaciones")
def crear(datos: Nueva):
    return _completa(almacen.crear_liquidacion(datos.cliente_id, datos.periodo))


@app.post("/api/liquidaciones/importar")
async def importar_papel(archivo: Annotated[UploadFile, File()]):
    """Crea la liquidación (y el cliente, si no está) a partir del FO 04-03 completo."""
    lectura = await _recibir(archivo)
    papel = lectura.papel
    if not papel:
        raise ArchivoInvalido("Ese archivo no es el papel de trabajo FO 04-03 completo. Para cargarlo, creá primero la liquidación del mes.")
    if not papel["cuit"]:
        raise ArchivoInvalido("El papel de trabajo no tiene el CUIT del cliente.")
    with almacen.candado:
        cliente = next((c for c in almacen.clientes() if c["cuit"] == papel["cuit"]), None)
        if not cliente:
            datos = Cliente(nombre=papel["cliente"] or papel["cuit"], cuit=papel["cuit"], jurisdicciones=[
                {k: j[k] for k in ("codigo", "coeficiente", "alicuota")} for j in papel["jurisdicciones"]])
            cliente = almacen.guardar_cliente(datos.model_dump())
        liq = almacen.crear_liquidacion(cliente["id"], papel["periodo"])
        almacen.aplicar_papel(almacen.incorporar(liq, archivo.filename or "FO 04-03", lectura), papel)
        return _completa(almacen.guardar_liquidacion(liq))


@app.get("/api/liquidaciones/{id_}")
def ver(id_: str):
    return _completa(almacen.liquidacion(id_))


@app.delete("/api/liquidaciones/{id_}", status_code=204)
def borrar(id_: str):
    almacen.borrar_liquidacion(id_)


@app.put("/api/liquidaciones/{id_}/manual")
def cambiar(id_: str, datos: Manual):
    with almacen.candado:
        liq = almacen.liquidacion(id_)
        liq.update(datos.model_dump())
        return _completa(almacen.guardar_liquidacion(liq))


@app.post("/api/liquidaciones/{id_}/archivos")
async def cargar(id_: str, archivos: Annotated[list[UploadFile], File()]):
    almacen.liquidacion(id_)
    lecturas: list[tuple[str, Lectura]] = []
    vistas: dict[str, tuple[str, Lectura]] = {}
    omitidos: list[str] = []
    for archivo in archivos:
        nombre = archivo.filename or ""
        try:
            lectura = await _recibir(archivo)
        except NoHaceFalta:
            if len(archivos) == 1:
                raise
            omitidos.append(nombre)
            continue
        repetidas = [c for c in lectura.clases if c in vistas]
        for clase in repetidas:
            # Dos archivos distintos del mismo tipo se pisarían: que la persona decida cuál va.
            if not _mismos_datos(vistas[clase][1], lectura, clase):
                raise ArchivoInvalido(f"«{vistas[clase][0]}» y «{nombre}» son los dos de {CLASES[clase]} y no dicen lo mismo. Cargá uno solo.")
        if repetidas and len(repetidas) == len(lectura.clases) and not lectura.papel:
            omitidos.append(nombre)
            continue
        vistas.update({c: (nombre, lectura) for c in lectura.clases})
        lecturas.append((nombre, lectura))
    with almacen.candado:
        liq = almacen.liquidacion(id_)
        for nombre, lectura in lecturas:
            papel = lectura.papel
            if papel:
                if papel["cuit"] and papel["cuit"] != liq["cuit"]:
                    raise ArchivoInvalido(f"{nombre}: es de otro CUIT ({papel['cuit']}).")
                if papel["periodo"] != liq["periodo"]:
                    raise ArchivoInvalido(f"{nombre}: es de otro mes ({papel['periodo'][5:]}/{papel['periodo'][:4]}).")
                almacen.aplicar_papel(liq, papel)
            almacen.incorporar(liq, nombre, lectura)
        return _completa(almacen.guardar_liquidacion(liq), omitidos)


def _clase(clase: str) -> str:
    if clase not in CLASES:
        raise HTTPException(404, "No existe ese tipo de archivo.")
    return clase


@app.delete("/api/liquidaciones/{id_}/archivos/{clase}")
def quitar_archivo(id_: str, clase: str):
    with almacen.candado:
        return _completa(almacen.guardar_liquidacion(almacen.quitar(almacen.liquidacion(id_), _clase(clase))))


@app.put("/api/liquidaciones/{id_}/archivos/{clase}/vacio")
def sin_movimientos(id_: str, clase: str):
    """La persona confirma que ese organismo no informó nada en el mes."""
    with almacen.candado:
        liq = almacen.incorporar(almacen.liquidacion(id_), "Sin movimientos", Lectura(clases={_clase(clase)}))
        return _completa(almacen.guardar_liquidacion(liq))


@app.get("/api/liquidaciones/{id_}/excel")
def bajar_excel(id_: str):
    liq = almacen.liquidacion(id_)
    return Response(excel.generar(liq, calculo.calcular(liq)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --- Bots ------------------------------------------------------------------------------------


@app.post("/api/liquidaciones/{id_}/descargar")
def descargar(id_: str, datos: Sitios):
    descargas.iniciar(id_, datos.sitios)
    return descargas.estado()


@app.get("/api/descarga")
def ver_descarga():
    return descargas.estado()


@app.post("/api/descarga/cancelar")
def cancelar_descarga():
    descargas.cancelar()
    return descargas.estado()
