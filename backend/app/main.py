"""API de la liquidación de IVA e IIBB. Solo atiende a esta PC (127.0.0.1)."""

from __future__ import annotations

import json
from datetime import date
import mimetypes
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import actualizacion, almacen, borrador, calculo, clientes_archivo, comparar, credenciales, deducciones, deducciones_sifere, descargas, excel, padron, provision, provision_xubio, proyeccion, vistas
from .lectores import CLASES, SIRCAR, ArchivoInvalido, Lectura, NoHaceFalta, leer, verificar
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


class Variable(BaseModel):
    """Un porcentaje que se le suma o se le resta al impuesto de una jurisdicción."""
    signo: Literal["suma", "resta"]
    porcentaje: float = Field(ge=0, le=100)
    sobre: Literal["impuesto", "base"] = "impuesto"
    motivo: str = Field(default="", max_length=80)


class JurisdiccionCliente(BaseModel):
    codigo: int = Field(ge=901, le=924)
    coeficiente: float = Field(ge=0, le=1)
    alicuota: float = Field(ge=0, le=100)
    # Sin coeficiente hasta la declaración anual: tributa por lo vendido en esa provincia. `alta`: AAAA-MM, si se sabe.
    nueva: bool = False
    alta: str | None = Field(default=None, pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")

    # None: todavía no se contestó si tiene; lista vacía: no tiene.
    variables: list[Variable] | None = Field(default=None, max_length=4)

    @model_validator(mode="after")
    def _sin_coeficiente(self):
        if self.nueva:
            self.coeficiente = 0
        else:
            self.alta = None
        return self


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
    # Si le hacen retenciones de tarjetas (SIRTAC): suma la hoja «Sirtac» al Excel.
    sirtac: bool = False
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
    sirtac: bool = False
    jurisdicciones: list[Jurisdiccion]
    transporte: Transporte
    iva: Iva
    vencimiento: str | None = None

    _repetidas = field_validator("jurisdicciones")(_sin_repetidas)

    @field_validator("vencimiento")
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
        if clase == "ventas_provincia":
            return sorted((p["clave"], p["provincia"], p["neto"]) for p in x.provincias)
        return sorted((m["cuit"], m["impuesto"], m["importe"]) for m in x.movimientos if m["clase"] == clase)
    return firma(a) == firma(b)


async def _recibir(archivo: UploadFile) -> tuple[Lectura, bytes]:
    contenido = await archivo.read(MAX_ARCHIVO + 1)
    if len(contenido) > MAX_ARCHIVO:
        raise ArchivoInvalido(f"{archivo.filename}: pesa más de 25 MB.")
    try:
        return leer(archivo.filename or "", contenido), contenido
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


def _importar(traido: dict, guardar: bool) -> dict:
    previo, datos, avisos = clientes_archivo.combinar(traido, almacen.clientes())
    fila = {**datos, "renglon": traido["renglon"], "avisos": avisos, "cambios": [], "claves": [], "error": None, "estado": "error", "id": None}
    try:
        if not datos["nombre"]:
            raise ValueError("Falta el nombre.")
        if not datos["cuit"]:
            raise ValueError("Falta el CUIT.")
        datos = Cliente(**datos).model_dump()
    except ValueError as e:
        error = e.errors()[0] if isinstance(e, ValidationError) else None
        fila["error"] = str(e) if not error else error["msg"].removeprefix("Value error, ") if error["type"] == "value_error" \
            else "Hay un coeficiente, una alícuota o un nombre que no es válido."
        return fila
    cuentas = {}
    for sistema, cuenta in traido["claves"].items():
        if not cuenta.get("clave"):
            if not (previo and credenciales.estado(sistema, previo["id"])["cargada"]):
                avisos.append(f"{sistema.upper()}: está el usuario pero falta la clave.")
            continue
        usuario = cuenta.get("usuario") or (credenciales.estado(sistema, previo["id"])["usuario"] if previo else "")
        if usuario:
            cuentas[sistema] = Clave(usuario=usuario, clave=cuenta["clave"])
        else:
            avisos.append(f"La clave de {sistema.upper()} no se guarda: falta el usuario.")
    fila["claves"] = list(cuentas)
    fila["cambios"] = clientes_archivo.diferencias(previo, datos) if previo else []
    fila["estado"] = "nuevo" if not previo else "cambia" if fila["cambios"] or cuentas else "igual"
    fila["id"] = previo["id"] if previo else None
    if guardar:
        if not previo or fila["cambios"]:
            fila["id"] = almacen.guardar_cliente(datos, fila["id"])["id"]
        for sistema, cuenta in cuentas.items():
            credenciales.guardar(sistema, cuenta.usuario, cuenta.clave, fila["id"])
    return fila


@app.post("/api/clientes/importar")
async def importar_clientes(archivo: Annotated[UploadFile | None, File()] = None, texto: Annotated[str, Form()] = "",
                            guardar: Annotated[bool, Form()] = False):
    """Clientes de un Excel o de un texto. Sin `guardar` solo muestra qué haría. Las claves no vuelven."""
    contenido = await archivo.read(MAX_ARCHIVO) if archivo else None
    traidos, avisos = clientes_archivo.leer(archivo.filename or "" if archivo else "", contenido, texto)
    return {"clientes": [_importar(t, guardar) for t in traidos], "avisos": avisos}


_PERIODO = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _periodo(periodo: str | None) -> str:
    if periodo is None:
        # El mes anterior: la provisión se hace cuando terminó el mes.
        hoy = date.today()
        return f"{hoy.year - (hoy.month == 1)}-{12 if hoy.month == 1 else hoy.month - 1:02d}"
    if not _PERIODO.match(periodo):
        raise HTTPException(400, "El mes tiene que ser AAAA-MM.")
    return periodo


def _ids(ids: str | None) -> list[str] | None:
    """Los clientes elegidos (ids separados por coma); sin el parámetro, todos."""
    return None if ids is None else [x for x in ids.split(",") if x]


@app.get("/api/deducciones")
def ver_deducciones(periodo: str | None = None):
    """Carga de deducciones en SIFERE: los lotes de percepciones y retenciones de ARBA y AGIP de cada cliente."""
    return _json(deducciones.vista(_periodo(periodo)))


@app.get("/api/deducciones/{periodo}/{cliente_id}/{lote}")
def bajar_lote(periodo: str, cliente_id: str, lote: str):
    try:
        liq = almacen.liquidacion(f"{cliente_id}_{_periodo(periodo)}")
        nombre, datos = deducciones.archivo(liq, lote)
    except (almacen.NoExiste, KeyError) as e:
        raise HTTPException(404, str(e.args[0])) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return Response(datos, media_type="text/plain", headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


@app.post("/api/deducciones/{periodo}/{cliente_id}/traer")
def traer_deducciones(periodo: str, cliente_id: str):
    """Los bots de ARBA y AGIP (según las jurisdicciones del cliente) bajan lo del mes a su liquidación."""
    try:
        cliente = almacen.cliente(cliente_id)
        sitios = deducciones.cliente_del_mes(cliente, _periodo(periodo))["sitios"]
        if not sitios:
            raise ValueError("El cliente no tiene CABA ni Buenos Aires entre sus jurisdicciones: no hay nada que traer de AGIP ni de ARBA.")
        liq = deducciones.preparar(cliente_id, _periodo(periodo))
        _sin_busqueda()
        descargas.iniciar(liq["id"], sitios)
    except almacen.NoExiste as e:
        raise HTTPException(404, str(e.args[0])) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return descargas.estado()


def _sin_busqueda() -> None:
    """SIFERE deja una sola sesión por CUIT: los bots que entran ahí van de a uno."""
    if padron.estado()["activa"]:
        raise ValueError("Se están buscando jurisdicciones nuevas: esperá a que termine.")


class EnSifere(BaseModel):
    cortar: bool = False  # Cerrar la sesión que ya esté abierta en SIFERE con ese CUIT.


@app.post("/api/deducciones/{periodo}/{cliente_id}/sifere/{tarea}")
def deducciones_en_sifere(periodo: str, cliente_id: str, tarea: str, datos: EnSifere):
    """Probar el recorrido en SIFERE sin importar, o importar los lotes en el borrador del mes. Solo desde los botones."""
    try:
        _sin_busqueda()
        deducciones_sifere.iniciar(tarea, _periodo(periodo), cliente_id, datos.cortar)
    except almacen.NoExiste as e:
        raise HTTPException(404, str(e.args[0])) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return deducciones_sifere.estado()


@app.get("/api/deducciones-sifere")
def ver_deducciones_sifere():
    return deducciones_sifere.estado()


@app.post("/api/deducciones-sifere/cancelar")
def cancelar_deducciones_sifere():
    deducciones_sifere.cancelar()
    return deducciones_sifere.estado()


@app.get("/api/deducciones-sifere/foto")
def ver_foto_sifere():
    imagen = deducciones_sifere.foto()
    if not imagen:
        raise HTTPException(404, "No quedó una foto.")
    return Response(imagen, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/provision")
def ver_provision(periodo: str | None = None, ids: str | None = None):
    """La hoja del asiento de provisión de IIBB del mes: un bloque por cliente elegido."""
    return _json(provision.vista(_periodo(periodo), _ids(ids)))


@app.get("/api/provision/{periodo}/excel")
def bajar_provision(periodo: str, ids: str | None = None):
    return Response(provision.excel(_periodo(periodo), _ids(ids)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/provision/{periodo}/ventas/{cliente_id}")
def ver_ventas_de_provision(periodo: str, cliente_id: str):
    """Lo que trajo el bot de Xubio para ese cliente, para la vista previa."""
    try:
        return _json(provision.traido(_periodo(periodo), cliente_id))
    except KeyError as e:
        raise HTTPException(404, e.args[0]) from e


class Elegidos(BaseModel):
    ids: list[str]


class CuentasAsiento(BaseModel):
    debe: str
    haber: str


@app.put("/api/provision/cuentas/{cliente_id}")
def elegir_cuentas_provision(cliente_id: str, datos: CuentasAsiento):
    """Las cuentas del asiento de provisión de un cliente (por código), de las que se trajeron de Xubio."""
    try:
        return provision.guardar_cuentas(cliente_id, debe=datos.debe, haber=datos.haber)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/provision/{periodo}/xubio/{tarea}")
def provision_en_xubio(periodo: str, tarea: str, datos: Elegidos):
    """Bajar las ventas de Xubio, probar el asiento sin guardarlo o subirlo. Solo desde los botones."""
    try:
        provision_xubio.iniciar(tarea, _periodo(periodo), datos.ids)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return provision_xubio.estado()


@app.get("/api/provision-xubio")
def ver_prueba_provision():
    return provision_xubio.estado()


@app.post("/api/provision-xubio/cancelar")
def cancelar_prueba_provision():
    provision_xubio.cancelar()
    return provision_xubio.estado()


@app.get("/api/provision-xubio/foto/{id_}")
def ver_foto_provision(id_: str):
    imagen = provision_xubio.foto(id_)
    if not imagen:
        raise HTTPException(404, "No quedó una foto.")
    return Response(imagen, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/clientes/modelo")
def modelo_clientes():
    return Response(clientes_archivo.modelo([_con_claves(c) for c in almacen.clientes()]),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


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
    lectura, contenido = await _recibir(archivo)
    papel = lectura.papel
    if not papel:
        raise ArchivoInvalido("Ese archivo no es el papel de trabajo FO 04-03 completo. Para cargarlo, creá primero la liquidación del mes.")
    if not papel["cuit"]:
        raise ArchivoInvalido("El papel de trabajo no tiene el CUIT del cliente.")
    with almacen.candado:
        cliente = next((c for c in almacen.clientes() if c["cuit"] == papel["cuit"]), None)
        if not cliente:
            datos = Cliente(nombre=papel["cliente"] or papel["cuit"], cuit=papel["cuit"], jurisdicciones=[
                {k: j[k] for k in ("codigo", "coeficiente", "alicuota", "nueva") if k in j} for j in papel["jurisdicciones"]])
            cliente = almacen.guardar_cliente(datos.model_dump())
        liq = almacen.crear_liquidacion(cliente["id"], papel["periodo"])
        nombre = archivo.filename or "FO 04-03.xlsx"
        almacen.aplicar_papel(almacen.incorporar(liq, nombre, lectura, almacen.guardar_original(liq, nombre, contenido)), papel)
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


@app.post("/api/liquidaciones/{id_}/rearmar")
def rearmar(id_: str):
    return _completa(almacen.rearmar_liquidacion(id_))


# --- Proyección de IVA: va aparte de la liquidación del mes ---------------------------------------


class CambioProyeccion(BaseModel):
    hasta: str | None = None
    saldo_tecnico: Importe | None = None
    saldo_libre: Importe | None = None


@app.get("/api/proyecciones")
def ver_proyecciones():
    return _json(proyeccion.lista())


@app.post("/api/proyecciones")
def abrir_proyeccion(datos: Nueva):
    return _json(proyeccion.ver(proyeccion.abrir(datos.cliente_id, datos.periodo)))


@app.get("/api/proyecciones/{id_}")
def ver_proyeccion(id_: str):
    return _json(proyeccion.ver(proyeccion.proyeccion(id_)))


@app.put("/api/proyecciones/{id_}")
def cambiar_proyeccion(id_: str, datos: CambioProyeccion):
    return _json(proyeccion.ver(proyeccion.cambiar(id_, datos.model_dump())))


@app.delete("/api/proyecciones/{id_}", status_code=204)
def borrar_proyeccion(id_: str):
    proyeccion.proyeccion(id_)
    almacen.borrar_liquidacion(id_)


@app.post("/api/proyecciones/{id_}/traer")
def traer_proyeccion(id_: str):
    _sin_busqueda()
    proyeccion.traer(id_)
    return descargas.estado()


@app.get("/api/proyecciones/{id_}/excel")
def bajar_proyeccion(id_: str):
    return Response(proyeccion.excel(proyeccion.proyeccion(id_)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/liquidaciones/{id_}/archivos")
async def cargar(id_: str, archivos: Annotated[list[UploadFile], File()]):
    actual = almacen.liquidacion(id_)
    lecturas: list[tuple[str, Lectura, bytes]] = []
    vistas: dict[str, tuple[str, Lectura]] = {}
    omitidos: list[str] = []
    for archivo in archivos:
        nombre = archivo.filename or ""
        try:
            lectura, contenido = await _recibir(archivo)
        except NoHaceFalta:
            if len(archivos) == 1:
                raise
            omitidos.append(nombre)
            continue
        if not lectura.papel:
            try:
                verificar(lectura, actual["cuit"], actual["periodo"])
            except ArchivoInvalido as e:
                raise ArchivoInvalido(f"{nombre}: {e}") from None
        # De SIRCAR hay un archivo por provincia: dos provincias distintas no se pisan.
        repetidas = [c for c in lectura.clases if c in vistas and not (c in SIRCAR and lectura.sircar and not lectura.sircar & vistas[c][1].sircar)]
        for clase in repetidas:
            # Dos archivos distintos del mismo tipo se pisarían: que la persona decida cuál va.
            if not _mismos_datos(vistas[clase][1], lectura, clase):
                raise ArchivoInvalido(f"«{vistas[clase][0]}» y «{nombre}» son los dos de {CLASES[clase]} y no dicen lo mismo. Cargá uno solo.")
        if repetidas and len(repetidas) == len(lectura.clases) and not lectura.papel:
            omitidos.append(nombre)
            continue
        vistas.update({c: (nombre, lectura) for c in lectura.clases})
        lecturas.append((nombre, lectura, contenido))
    with almacen.candado:
        liq = almacen.liquidacion(id_)
        for nombre, lectura, contenido in lecturas:
            papel = lectura.papel
            if papel:
                if papel["cuit"] and papel["cuit"] != liq["cuit"]:
                    raise ArchivoInvalido(f"{nombre}: es de otro CUIT ({papel['cuit']}).")
                if papel["periodo"] != liq["periodo"]:
                    raise ArchivoInvalido(f"{nombre}: es de otro mes ({papel['periodo'][5:]}/{papel['periodo'][:4]}).")
                almacen.aplicar_papel(liq, papel)
            almacen.incorporar(liq, nombre, lectura, almacen.guardar_original(liq, nombre, contenido))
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


@app.get("/api/liquidaciones/{id_}/archivos/{clase}/vista")
def ver_archivo(id_: str, clase: str):
    liq = almacen.liquidacion(id_)
    if not any(a["clase"] == _clase(clase) for a in liq["archivos"]):
        raise HTTPException(404, "Ese archivo no está cargado.")
    return _json(vistas.ver(liq, clase, almacen.original(liq, clase)))


@app.get("/api/liquidaciones/{id_}/archivos/{clase}/original")
def bajar_original(id_: str, clase: str):
    guardado = almacen.original(almacen.liquidacion(id_), _clase(clase))
    if not guardado:
        raise HTTPException(404, "No quedó una copia de ese archivo.")
    # Siempre como descarga: lo que vino de afuera no se abre dentro de la página.
    return Response(guardado[1], media_type="application/octet-stream", headers={"Content-Disposition": "attachment"})


def _con_archivos(id_: str) -> dict:
    """La liquidación, si tiene todos los archivos obligatorios: sin ellos el Excel saldría mal."""
    liq = almacen.liquidacion(id_)
    faltan = calculo.faltantes(liq)
    if faltan:
        raise ValueError(f"Todavía no se puede armar el Excel. Falta cargar: {', '.join(CLASES[c] for c in faltan)}.")
    return liq


@app.get("/api/liquidaciones/{id_}/liq")
def ver_liq(id_: str):
    liq = almacen.con_detalle(_con_archivos(id_))
    return _json(excel.vista(liq))


@app.post("/api/liquidaciones/{id_}/comparar")
async def comparar_con(id_: str, archivo: Annotated[UploadFile, File()]):
    """Contra un FO 04-03 ya hecho. No guarda nada."""
    lectura, contenido = await _recibir(archivo)
    return _json(comparar.comparar(_con_archivos(id_), archivo.filename or "el Excel", contenido, lectura))


@app.post("/api/prueba")
async def probar(archivo: Annotated[UploadFile, File()]):
    """La hoja «Liq» armada solo con los datos de un FO 04-03, al lado de la que trae. No guarda nada."""
    lectura, contenido = await _recibir(archivo)
    return _json(comparar.probar(archivo.filename or "el Excel", contenido, lectura))


@app.post("/api/prueba/excel")
async def bajar_prueba(archivo: Annotated[UploadFile, File()]):
    lectura, _ = await _recibir(archivo)
    liq = comparar.solo_del_archivo(archivo.filename or "el Excel", lectura)
    return Response(excel.generar(liq),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/liquidaciones/{id_}/borrador")
def ver_borrador(id_: str):
    liq = _con_archivos(id_)
    return _json(borrador.vista(liq, calculo.calcular(liq)))


@app.get("/api/liquidaciones/{id_}/borrador/excel")
def bajar_borrador(id_: str):
    liq = _con_archivos(id_)
    return Response(borrador.excel(liq, calculo.calcular(liq)),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/api/liquidaciones/{id_}/excel")
def bajar_excel(id_: str):
    liq = almacen.con_detalle(_con_archivos(id_))
    return Response(excel.generar(liq),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --- Bots ------------------------------------------------------------------------------------


@app.post("/api/liquidaciones/{id_}/descargar")
def descargar(id_: str, datos: Sitios):
    _sin_busqueda()
    descargas.iniciar(id_, datos.sitios)
    return descargas.estado()


@app.get("/api/descarga")
def ver_descarga():
    return descargas.estado()


@app.get("/api/descarga/captura/{sitio}")
def ver_captura(sitio: str):
    """La pantalla del sitio en el momento en que frenó el bot."""
    imagen = descargas.captura(sitio)
    if not imagen:
        raise HTTPException(404, "No quedó una captura.")
    return Response(imagen, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/descarga/cancelar")
def cancelar_descarga():
    descargas.cancelar()
    return descargas.estado()


# --- Jurisdicciones nuevas, según el Padrón Web ---------------------------------------------------


class BuscarJurisdicciones(BaseModel):
    cliente_id: str
    periodo: str | None = Field(default=None, pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")


@app.post("/api/padron")
def buscar_jurisdicciones(datos: BuscarJurisdicciones):
    padron.iniciar(datos.cliente_id, datos.periodo)
    return padron.estado()


@app.get("/api/padron")
def ver_padron():
    return padron.estado()


@app.post("/api/padron/cancelar")
def cancelar_padron():
    padron.cancelar()
    return padron.estado()


@app.get("/api/padron/foto")
def ver_foto_padron():
    imagen = padron.foto()
    if not imagen:
        raise HTTPException(404, "No quedó una captura.")
    return Response(imagen, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/liquidaciones/{id_}/padron")
def aplicar_padron(id_: str):
    return _completa(padron.aplicar(id_))


# --- Versión nueva de la app --------------------------------------------------------------------

@app.get("/api/actualizacion")
def ver_actualizacion():
    return actualizacion.buscar()


@app.get("/api/actualizacion/estado")
def estado_actualizacion():
    return actualizacion.estado()


@app.post("/api/actualizacion/bajar")
def bajar_actualizacion():
    info = actualizacion.buscar(forzar=True)
    if not (info["hay_nueva"] and info["puede_instalar"]):
        raise HTTPException(400, "No se pudo llegar a la versión nueva. Fijate si hay internet y probá de nuevo.")
    return actualizacion.bajar()


@app.post("/api/actualizacion/instalar")
def instalar_actualizacion():
    return actualizacion.instalar_ahora(descargas.estado()["activa"])


# --- La página, en la app de escritorio ---------------------------------------------------------
# En desarrollo la sirve Angular; la app instalada dice en LIQUIDACION_WEB dónde quedó compilada.

if os.environ.get("LIQUIDACION_WEB"):
    WEB = Path(os.environ["LIQUIDACION_WEB"]).resolve()
    # En algunas PC el registro de Windows dice que un .js es texto y el navegador no lo ejecuta.
    mimetypes.add_type("text/javascript", ".js")

    @app.get("/{ruta:path}", include_in_schema=False)
    def pagina(ruta: str):
        if ruta.startswith("api/"):
            raise HTTPException(404, "No existe.")
        archivo = (WEB / ruta).resolve()
        if ruta and archivo.is_file() and archivo.is_relative_to(WEB):
            return FileResponse(archivo)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
