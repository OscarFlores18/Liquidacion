"""Jurisdicciones nuevas: tributan por lo vendido en su provincia y el resto se reparte por coeficiente."""

import io
import time
from datetime import datetime

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import almacen, borrador, calculo, clientes_archivo, comparar, descargas, excel, padron, provision
from app.bots.arca import leer_padron
from app.bots.comun import FalloBot
from app.lectores import ArchivoInvalido, leer
from app.main import app
from conftest import a_bytes, fila_libro, libro_iva, papel

api = TestClient(app)
CUIT = "30712345671"
PROVINCIAS = ["Fecha", "Documento", "Cliente", "CUIT", "Producto/Servicio", "Observaciones", "Importe Neto", "Importe Impuesto", "Importe Bruto", "Provincia"]
SIRCAR = ["CUIT", "Agente", "Mes", "Año", "DDJJ", "Rect", "Comprobante", "Tipo Comprobante", "Letra Compr", "Letra Compr", "Monto Sujeto", "Alícuota",
          "Monto Percibido", "Fecha Percepción", "Tipo Operación", "Nro Constancia"]


def planilla(*filas) -> bytes:
    wb = openpyxl.Workbook()
    for f in filas:
        wb.active.append(f)
    return a_bytes(wb)


def ventas() -> bytes:
    nc = fila_libro("20/10/2026", "A-00001-00000001", -1000.0, -210.0)
    nc[1] = "Nota Crédito"
    return libro_iva("Cliente", [fila_libro("05/10/2026", "A-00001-00000001", 60000.0, 12600.0), fila_libro("06/10/2026", "A-00001-00000002", 30000.0, 6300.0),
                                 fila_libro("07/10/2026", "A-00001-00000003", 11000.0, 2310.0), nc])


def por_provincia(tercera="Córdoba") -> bytes:
    def fila(documento, neto, provincia):
        return [datetime(2026, 10, 5), documento, "EMPRESA UNO SA", "30-50000001-5", "SERVICIO", "", neto, neto * 0.21, neto * 1.21, provincia]
    return planilla(PROVINCIAS, fila("Factura de Venta N° A-00001-00000001", 50000.0, "Santa Fe"), fila("Factura de Venta N° A-00001-00000001", 10000.0, "Santa Fe"),
                    fila("Factura de Venta N° A-00001-00000002", 30000.0, "Ciudad Autónoma de Buenos Aires"), fila("Factura de Venta N° A-00001-00000003", 11000.0, tercera),
                    fila("Nota de Crédito N° A-00001-00000001", -1000.0, "Buenos Aires"))


def sircar(importe=300.0, titulo=None) -> bytes:
    return planilla(*([[titulo]] if titulo else []), SIRCAR, ["30-50000001-5", "AGENTE SA", 10, 2026, 123.0, 1, 904100016379.0, "Factura", "A", "559 - RG 15/97", 10000.0, 3.0,
                                                               importe, datetime(2026, 10, 9), None, None])


JURISDICCIONES = [{"codigo": 901, "coeficiente": 0.6, "alicuota": 3}, {"codigo": 902, "coeficiente": 0.4, "alicuota": 1.5},
                  {"codigo": 921, "coeficiente": 0.3, "alicuota": 4.5, "nueva": True}]


def crear(jurisdicciones=JURISDICCIONES, **cambios) -> str:
    c = api.post("/api/clientes", json={"nombre": "PRUEBA SRL", "cuit": CUIT, "jurisdicciones": jurisdicciones, **cambios}).json()
    return api.post("/api/liquidaciones", json={"cliente_id": c["id"], "periodo": "2026-10"}).json()["id"]


def cargar(id_, *archivos):
    return api.post(f"/api/liquidaciones/{id_}/archivos", files=[("archivos", (n, d)) for n, d in archivos])


def test_la_nueva_tributa_por_sus_ventas_y_el_resto_por_coeficiente():
    id_ = crear()
    # Sin las provincias no se puede cerrar: la nueva daría cero.
    r = cargar(id_, ("ventas.xlsx", ventas())).json()["resultado"]
    assert "ventas_provincia" in r["faltan"] and any(c["titulo"] == "Falta cargar Ventas por Provincia" for c in r["controles"])
    r = cargar(id_, ("provincias.xlsx", por_provincia())).json()["resultado"]
    filas = {f["codigo"]: f for f in r["iibb"]["filas"]}
    # 60.000 son de Santa Fe; los otros 40.000 (con los 11.000 de Córdoba, donde no está) se reparten 60/40.
    assert (filas[921]["coeficiente"], filas[921]["imponible"], filas[921]["impuesto"]) == (0, 60000, 2700)
    assert (filas[901]["imponible"], filas[902]["imponible"]) == (24000, 16000)
    assert r["base"] == 100000 and r["iibb"]["reparto_ok"] and r["asiento_iibb"]["balancea"] and "ventas_provincia" not in r["faltan"]
    avisos = {c["titulo"]: c["detalle"] for c in r["controles"]}
    assert "Córdoba: $ 11.000,00" in avisos["Hay ventas en provincias donde el cliente no está"]


def test_el_orden_de_los_archivos_no_cambia_y_se_puede_quitar():
    id_ = crear()
    r = cargar(id_, ("provincias.xlsx", por_provincia()), ("ventas.xlsx", ventas())).json()["resultado"]
    assert next(f for f in r["iibb"]["filas"] if f["codigo"] == 921)["imponible"] == 60000
    vista = api.get(f"/api/liquidaciones/{id_}/archivos/ventas_provincia/vista").json()
    assert len(vista["leido"]["filas"]) == 4 and vista["leido"]["totales"] == [100000]
    assert "ventas_provincia" in api.delete(f"/api/liquidaciones/{id_}/archivos/ventas_provincia").json()["resultado"]["faltan"]


def test_sin_jurisdiccion_nueva_nada_cambia():
    id_ = crear(JURISDICCIONES[:2])
    antes = cargar(id_, ("ventas.xlsx", ventas())).json()["resultado"]
    despues = cargar(id_, ("provincias.xlsx", por_provincia())).json()["resultado"]
    assert antes == despues
    hojas = excel.libro_para_ver(almacen.con_detalle(almacen.liquidacion(id_)))
    assert hojas[0].celdas[8, 2].valor.count("-") == 0 and (5, 23) not in hojas[1].celdas


@pytest.mark.parametrize("categoria", ["ri", "mono"])
def test_el_excel_da_lo_mismo_y_se_vuelve_a_leer(categoria):
    id_ = crear(categoria=categoria)
    cargar(id_, ("ventas.xlsx", ventas()), ("provincias.xlsx", por_provincia()), ("SIRCAR percepciones 921.xlsx", sircar()))
    liq = almacen.con_detalle(almacen.liquidacion(id_))
    r = calculo.calcular(liq)
    libro = excel.libro_para_ver(liq)
    calc = borrador.Calculadora(libro)
    liq_hoja = libro[0].nombre
    for f, fila in ((14, 901), (16, 902), (35, 921)):
        esperado = next(x for x in r["iibb"]["filas"] if x["codigo"] == fila)
        assert calc.valor(liq_hoja, f, 3) == pytest.approx(float(esperado["imponible"]))
        assert calc.valor(liq_hoja, f, 11) == pytest.approx(float(esperado["percepciones"]))
        assert calc.valor(liq_hoja, f, 13) == pytest.approx(float(esperado["a_pagar"]))
    assert calc.valor(liq_hoja, 40, 3) == pytest.approx(float(r["base"]))
    assert calc.valor(liq_hoja, 8, 2) == pytest.approx(float(r["iibb"]["general"]))
    releido = calculo.calcular(comparar.solo_del_archivo("FO.xlsx", leer("FO.xlsx", excel.generar(liq))) | {"categoria": categoria})
    assert releido["iibb"] == r["iibb"]
    # El borrador de tres hojas también.
    b = borrador.hojas(liq, r)
    fila = next(f for (f, c), x in b[0].celdas.items() if c == 1 and str(x.valor).startswith("901 -"))
    assert borrador.Calculadora(b).valor(b[0].nombre, fila, 3) == pytest.approx(float(r["iibb"]["filas"][0]["imponible"]))


def test_sircar_de_a_una_provincia():
    id_ = crear()
    r = cargar(id_, ("SIRCAR percepciones 921.xlsx", sircar(300.0)), ("SIRCAR percepciones 904.xlsx", sircar(50.0))).json()
    assert next(a for a in r["archivos"] if a["clase"] == "sircar_per")["cargado"]["cantidad"] == 2
    assert next(f for f in r["resultado"]["iibb"]["filas"] if f["codigo"] == 921)["percepciones"] == 300
    # Volver a cargar una provincia reemplaza solo esa.
    cargar(id_, ("SIRCAR percepciones 921.xlsx", sircar(280.0)))
    assert sorted((m["impuesto"], m["importe"]) for m in almacen.liquidacion(id_)["movimientos"]) == [(904, 50), (921, 280)]


def test_sircar_dice_de_que_provincia_es():
    m = leer("reporte.xlsx", sircar(titulo="921 - SANTA FE")).movimientos[0]
    assert (m["impuesto"], m["cuit"], m["fecha"], m["numero"], m["nombre"]) == (921, "30500000015", "2026-10-09", "904100016379", "AGENTE SA")
    assert leer("reporte.xlsx", sircar(titulo="SANTA FE - DESCARGA")).movimientos[0]["impuesto"] == 921
    with pytest.raises(ArchivoInvalido, match="de qué provincia"):
        leer("reporte.xlsx", sircar())


def test_sircar_como_lo_baja_sifere():
    """Con los dos renglones de título, una columna vacía adelante y sin la letra en las retenciones."""
    titulos = [None, "CUIT", "Agente", "Mes", "Año", "DDJJ", "Rect", "Comprobante", "Tipo Comprobante", "Régimen", "Monto Sujeto", "Alícuota", "Monto Retenido",
               "Fecha Retención", "Tipo Operación", "Fecha Constancia", "Nro Constancia", "Nro Constancia Original"]
    cabeza = [[None, "Retenciones SIRCAR - Jurisdicción 921 - Período 10/2026 al 10/2026"], [None, "Contribuyente 30-71234567-1 - PRUEBA SRL"], titulos]
    lectura = leer("SrcRetencionesListX.xlsx", planilla(*cabeza, [None, "30-50000001-5", "AGENTE SA", 10, 2026, 1.0, 0, 55.0, "Factura", "504", 1000.0, 5.0, 50.0, "09/10/2026"]))
    m = lectura.movimientos[0]
    assert (m["clase"], m["impuesto"], m["importe"], m["fecha"], lectura.titular) == ("sircar_ret", 921, 50, "2026-10-09", CUIT)
    # Una provincia sin nada no borra lo de las otras.
    assert leer("SrcRetencionesListX.xlsx", planilla(*cabeza)).sircar == {921}


def test_retenciones_de_arba_pegadas_en_once_columnas():
    wb = openpyxl.load_workbook(io.BytesIO(papel()))
    for i, v in enumerate(["30500000015", "2026-10-03", "O", "", "00001", "", "66907", "", "", "", 1500.25, 1500.25], start=1):
        wb["Ret IIBB"].cell(30, i, v)
    assert [m["importe"] for m in leer("FO.xlsx", a_bytes(wb)).movimientos if m["clase"] == "arba_ret"] == [1500.25]


def test_todas_nuevas_y_aviso_de_abril():
    solo = [{**JURISDICCIONES[2], "alta": "2026-10"}]
    liq = {"periodo": "2027-04", "archivos": [], "movimientos": [], "jurisdicciones": solo, "transporte": {}, "iva": {}, "comprobantes": {"compras": [], "ventas": [
        {"fecha": "2027-04-05", "tipo": "Factura", "numero": "A-1-1", "nombre": "X", "cuit": "", "neto": {"21": 100}, "iva": {"21": 21}, "no_gravado": 0, "total": 121, "provincia": "Santa Fe"}]}}
    r = calculo.calcular(liq)
    assert r["iibb"]["reparto_ok"] and any("ya tiene coeficiente" in c["titulo"] for c in r["controles"])
    assert not any("ya tiene coeficiente" in c["titulo"] for c in calculo.calcular(liq | {"periodo": "2027-03"})["controles"])
    liq["comprobantes"]["ventas"][0]["provincia"] = "Salta"
    assert any("sin repartir" in c["titulo"] for c in calculo.calcular(liq)["controles"])


def test_el_padron_agrega_la_nueva_y_avisa_la_vieja():
    padron = leer_padron([["901 - Capital Federal", "02/05/2019", ""], ["904 - Córdoba", "01/03/2020", ""], ["913 - Mendoza", "01/03/2020", "31/12/2024"],
                          ["921 - Santa Fe", "15/09/2026", ""], ["915 - Neuquén", "01/12/2026", ""]])
    id_ = crear(JURISDICCIONES[:2])
    liq = almacen.liquidacion(id_)
    hecho, problemas = almacen.aplicar_padron(liq, padron)
    assert len(hecho) == 1 and "921 Santa Fe" in hecho[0] and len(problemas) == 1 and "904 Córdoba" in problemas[0]
    ficha = almacen.cliente(liq["cliente_id"])["jurisdicciones"]
    for lista in (liq["jurisdicciones"], ficha):
        assert [(j["codigo"], j.get("nueva", False), j.get("alta")) for j in lista][-1] == (921, True, "2026-09")
    assert almacen.aplicar_padron(liq, padron)[0] == []
    assert almacen.nueva("x", almacen.cliente(liq["cliente_id"]), "2026-11")["jurisdicciones"][-1]["nueva"]


def test_el_bot_carga_provincias_sircar_y_padron(monkeypatch):
    id_ = crear(JURISDICCIONES[:2])
    cliente = almacen.liquidacion(id_)["cliente_id"]
    api.put(f"/api/clientes/{cliente}/claves/arca", json={"usuario": "u", "clave": "c"})

    def bajar(pedido):
        pedido.padron = {921: ("2026-10-01", None)}
        pedido.bajado("SIRCAR percepciones 921 - reporte.xlsx", sircar(), "SIRCAR")
        pedido.sin_datos.add("sircar_ret")
    monkeypatch.setattr(descargas.arca, "bajar", bajar)
    descargas._estado["activa"] = False
    descargas._estado["sitios"] = [{"clave": "arca"}]
    descargas._un_sitio("arca", almacen.liquidacion(id_), almacen.cliente(cliente))
    liq = almacen.liquidacion(id_)
    assert liq["jurisdicciones"][-1]["nueva"] and [m["importe"] for m in liq["movimientos"]] == [300]
    assert "jurisdicción nueva 921 Santa Fe" in descargas._estado["sitios"][0]["detalle"]


def test_provision_con_jurisdiccion_nueva():
    id_ = crear()
    cliente = almacen.liquidacion(id_)["cliente_id"]
    provision.anotar("2026-10", cliente, ventas=leer("v.xlsx", ventas()).ventas, archivo="v.xlsx", error="")
    b = provision.bloque(almacen.cliente(cliente), "2026-10")
    assert not b["listo"] and "Ventas por Provincia" in b["error"]
    provision.anotar("2026-10", cliente, provincias=leer("p.xlsx", por_provincia()).provincias)
    b = provision.bloque(almacen.cliente(cliente), "2026-10")
    # 60.000 de Santa Fe van a su fila y 29.000 se reparten 60/40. Los 11.000 de Córdoba, donde no está, van a la que más vendió: Santa Fe.
    assert b["listo"] and not b["altas"] and [f["base"] for f in b["filas"]] == [17400, 11600, 71000]
    assert b["avisos"] == ["Se sumaron $ 11.000,00 a Santa Fe, la que más vendió, de provincias sin alta: Córdoba $ 11.000,00."]
    h = provision.hoja("2026-10", [b])
    assert borrador.Calculadora([h]).valor(h.nombre, 6, 6) == pytest.approx(b["anticipo"]) == pytest.approx(522 + 174 + 3195)


@pytest.mark.parametrize("mendoza, alta", [(2000000.0, False), (15000000.0, False), (15000000.01, True)])
def test_lo_vendido_donde_no_esta_de_alta_va_a_la_que_mas_vendio(mendoza, alta):
    """Buenos Aires vendió más, y las demás provincias no están en la ficha."""
    cliente = almacen.cliente(almacen.liquidacion(crear(JURISDICCIONES[:2]))["cliente_id"])
    netos = {"Buenos Aires": 50000000.25, "Ciudad Autónoma de Buenos Aires": 40000000.10, "Cordoba": -100000.0, "Entre Ríos": 1000000.0,
             "Mendoza": mendoza, "Santa Fe": 300000.40, "": 700000.30}
    una = leer("v.xlsx", ventas()).ventas[0]
    lista = [{**una, "numero": f"A-00001-{i:08}", "neto": {"21": n}, "no_gravado": 0.0} for i, n in enumerate(netos.values(), 1)]
    provision.anotar("2026-10", cliente["id"], ventas=lista, archivo="v.xlsx", error="")
    b = provision.bloque(cliente, "2026-10")
    # Sin ese informe se calcula como siempre, por coeficiente, y se avisa.
    assert b["listo"] and [f["base"] for f in b["filas"]] == [pytest.approx(b["base"] * k, abs=0.01) for k in (0.6, 0.4)]
    assert "No se revisó" in b["altas"][0] and "Bajá de nuevo" in b["altas"][0]
    provision.anotar("2026-10", cliente["id"], sin_provincias="Sin permiso.")
    assert provision.bloque(cliente, "2026-10")["altas"][0].endswith("Sin permiso.")
    provision.anotar("2026-10", cliente["id"], provincias=[{"clave": calculo.clave_comprobante(v["tipo"], v["numero"]), "provincia": p} for v, p in zip(lista, netos)])
    b = provision.bloque(cliente, "2026-10")
    otras = round(sum(netos.values()) - 90000000.35, 2)
    caba, bsas = [f["base"] for f in b["filas"]]
    assert caba == round(90000000.35 * 0.6, 2) and bsas == pytest.approx(90000000.35 * 0.4 + otras, abs=0.01)
    assert caba + bsas == pytest.approx(b["base"], abs=0.01) and b["base"] == pytest.approx(sum(netos.values()))
    assert any("a Buenos Aires, la que más vendió" in a and "Córdoba $ -100.000,00" in a for a in b["avisos"])
    assert any("$ 700.000,30 en ventas sin provincia" in a for a in b["avisos"])
    assert len(b["altas"]) == alta and all("Hablar con el cliente" in a and "en Mendoza" in a for a in b["altas"])
    # El Excel, con sus fórmulas, da lo mismo que la pantalla.
    h = provision.hoja("2026-10", [b])
    c = borrador.Calculadora([h])
    assert c.valor(h.nombre, 5, 4) == pytest.approx(b["base"], abs=0.02) and c.valor(h.nombre, 5, 6) == pytest.approx(b["anticipo"], abs=0.02)


def test_el_excel_de_clientes_no_borra_la_marca_de_nueva():
    previo = {"nombre": "PRUEBA SRL", "cuit": CUIT, "jurisdicciones": [{**JURISDICCIONES[2], "coeficiente": 0, "alta": "2026-10"}]}
    traido = {"nombre": "PRUEBA SRL", "cuit": CUIT, "categoria": None, "avisos": [], "jurisdicciones": {921: {"coeficiente": 0.0, "alicuota": 4.5}}}
    assert clientes_archivo.combinar(traido, [previo])[1]["jurisdicciones"][0]["nueva"]
    traido["jurisdicciones"][921]["coeficiente"] = 0.2
    assert not clientes_archivo.combinar(traido, [previo])[1]["jurisdicciones"][0].get("nueva")


def buscar(monkeypatch, id_, resultado):
    """Corre la búsqueda sin entrar a ningún sitio y devuelve cómo quedó."""
    cliente = almacen.liquidacion(id_)["cliente_id"]
    monkeypatch.setattr(padron, "_estado", dict(padron._VACIO))
    monkeypatch.setitem(descargas._estado, "activa", False)
    assert "clave de ARCA" in api.post("/api/padron", json={"cliente_id": cliente}).json()["detail"]
    api.put(f"/api/clientes/{cliente}/claves/arca", json={"usuario": "u", "clave": "c"})

    def bajar(pedido):
        if isinstance(resultado, Exception):
            raise resultado
        assert not pedido.visible
        pedido.padron = resultado
    monkeypatch.setattr(padron.arca, "bajar_padron", bajar)
    assert api.post("/api/padron", json={"cliente_id": cliente, "periodo": "2026-10"}).status_code == 200
    for _ in range(100):
        if not padron.estado()["activa"]:
            break
        time.sleep(0.02)
    return api.get("/api/padron").json(), cliente


def test_el_boton_busca_y_no_guarda_hasta_aplicar(monkeypatch):
    id_ = crear(JURISDICCIONES[:2])
    b, cliente = buscar(monkeypatch, id_, {901: ("2019-05-02", None), 904: ("2020-03-01", None), 921: ("2026-09-15", None)})
    assert b["situacion"] == "ok" and [j["codigo"] for j in b["nuevas"]] == [921] and [j["codigo"] for j in b["otras"]] == [904]
    assert len(almacen.cliente(cliente)["jurisdicciones"]) == 2
    r = api.post(f"/api/liquidaciones/{id_}/padron").json()
    assert (r["jurisdicciones"][-1]["codigo"], r["jurisdicciones"][-1]["nueva"]) == (921, True)
    assert almacen.cliente(cliente)["jurisdicciones"][-1]["codigo"] == 921


def test_si_la_ficha_ya_la_tiene_la_liquidacion_toma_su_alicuota(monkeypatch):
    id_ = crear(JURISDICCIONES[:2])
    ficha = almacen.cliente(almacen.liquidacion(id_)["cliente_id"])
    api.put(f"/api/clientes/{ficha['id']}", json={**ficha, "jurisdicciones": JURISDICCIONES})
    liq = almacen.liquidacion(id_)
    hecho, _ = almacen.aplicar_padron(liq, {921: ("2026-09-15", None)})
    assert liq["jurisdicciones"][-1]["alicuota"] == 4.5 and "falta su" not in hecho[0]


def test_si_la_busqueda_falla_no_se_puede_aplicar(monkeypatch):
    id_ = crear(JURISDICCIONES[:2])
    b, _ = buscar(monkeypatch, id_, FalloBot("ARCA no dejó entrar."))
    assert b["situacion"] == "error" and "no dejó entrar" in b["detalle"]
    assert api.post(f"/api/liquidaciones/{id_}/padron").status_code == 400
