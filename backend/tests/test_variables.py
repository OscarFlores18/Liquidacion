"""Lo que se le suma o se le resta al impuesto de una jurisdicción, y los dos 10 % de Chaco."""

import pytest
from fastapi.testclient import TestClient

from app import almacen, calculo, clientes_archivo, excel, provision
from app.lectores import leer
from app.main import app
from test_jurisdicciones import CUIT, por_provincia, ventas

api = TestClient(app)
RESTA = {"signo": "resta", "porcentaje": 10, "sobre": "impuesto", "motivo": "bonificación Ley 2077-F"}
SUMA = {"signo": "suma", "porcentaje": 10, "sobre": "impuesto", "motivo": "adicional Ley 666-K"}


def crear(variables, codigo=906, coeficiente=0.4, alicuota=3.5):
    filas = [{"codigo": 901, "coeficiente": round(1 - coeficiente, 4), "alicuota": 3}, {"codigo": codigo, "coeficiente": coeficiente, "alicuota": alicuota, "variables": variables}]
    if codigo == 901:
        filas = [{**filas[1], "coeficiente": 1}]
    for vieja in api.get("/api/liquidaciones").json():
        api.delete(f"/api/liquidaciones/{vieja['id']}")
    for previo in almacen.clientes():
        api.delete(f"/api/clientes/{previo['id']}")
    r = api.post("/api/clientes", json={"nombre": "PRUEBA SRL", "cuit": CUIT, "jurisdicciones": filas})
    assert r.status_code == 200, r.text
    id_ = api.post("/api/liquidaciones", json={"cliente_id": r.json()["id"], "periodo": "2026-10"}).json()["id"]
    assert api.post(f"/api/liquidaciones/{id_}/archivos", files=[("archivos", ("ventas.xlsx", ventas()))]).status_code == 200
    return almacen.liquidacion(id_)


def fila(liq, codigo=906):
    return next(f for f in calculo.calcular(liq)["iibb"]["filas"] if f["codigo"] == codigo)


# Base 100.000 por 0,4 al 3,5 %: impuesto 1.400.
@pytest.mark.parametrize("variables, queda", [
    ([RESTA], 1260), ([SUMA], 1540), ([SUMA, RESTA], 1400), ([], 1400), (None, 1400), ([{**RESTA, "sobre": "base", "porcentaje": 1}], 1000)])
def test_suma_y_resta(variables, queda):
    f = fila(crear(variables))
    assert f["impuesto"] == 1400 and f["a_pagar"] == queda


def test_se_informa_y_llega_al_asiento():
    r = calculo.calcular(crear([RESTA]))
    texto = r["iibb"]["avisos_impuesto"][0]
    assert "Chaco" in texto and "restó el 10 %" in texto and "$ 140,00" in texto and "$ 1.260,00" in texto
    assert r["asiento_iibb"]["balancea"] and r["asiento_iibb"]["filas"][0]["debe"] == 1800 + 1260


def controles(liq, nivel):
    return [c["titulo"] for c in calculo.calcular(liq)["controles"] if c["nivel"] == nivel]


def test_chaco_se_pregunta_hasta_que_se_contesta():
    assert any("Chaco" in t for t in controles(crear(None), "aviso"))
    liq = crear([])
    assert not any("Chaco" in t for t in controles(liq, "aviso"))


def test_avisa_lo_que_esta_mal():
    assert any("Falta el porcentaje" in t for t in controles(crear([{**RESTA, "porcentaje": 0}]), "aviso"))
    assert any("resta más que el impuesto" in t for t in controles(crear([{**RESTA, "sobre": "base"}]), "error"))
    r = api.post("/api/clientes", json={"nombre": "X", "cuit": CUIT, "jurisdicciones": [{"codigo": 906, "coeficiente": 1, "alicuota": 3, "variables": [{**RESTA, "porcentaje": 120}]}]})
    assert r.status_code >= 400


@pytest.mark.parametrize("codigo", [901, 906, 918])
def test_el_excel_da_lo_mismo(codigo):
    """Las fórmulas del FO y del borrador contra la cuenta; en CABA, con transporte."""
    liq = crear([RESTA, {**SUMA, "sobre": "base", "porcentaje": 0.5}], codigo)
    if codigo == 901:
        liq["transporte"] = {"base": 20000.0, "alicuota": 2.0}
    almacen.guardar_liquidacion(liq)
    f = fila(liq, codigo)
    esperado = float(f["impuesto"] + f["adicional"])
    for clase in calculo.faltantes(liq):
        assert api.put(f"/api/liquidaciones/{liq['id']}/archivos/{clase}/vacio").status_code == 200
    for ruta in ("liq", "borrador"):
        assert f"{f['a_pagar']:.2f}" in valores(api.get(f"/api/liquidaciones/{liq['id']}/{ruta}").json()), (ruta, esperado)


def valores(dato) -> set[str]:
    """Todos los números de una hoja, a dos decimales."""
    if isinstance(dato, dict):
        return set().union(*(valores(v) for v in dato.values())) if dato else set()
    if isinstance(dato, list):
        return set().union(*(valores(v) for v in dato)) if dato else set()
    if isinstance(dato, (int, float)) and not isinstance(dato, bool):
        return {f"{dato:.2f}"}
    return {dato.replace(".", "").replace(",", ".")} if isinstance(dato, str) else set()


def test_volver_a_cargar_el_papel_no_borra_la_variable():
    liq = crear([RESTA])
    papel = leer("FO.xlsx", excel.generar(liq)).papel
    assert next(j for j in almacen.aplicar_papel(liq, papel)["jurisdicciones"] if j["codigo"] == 906)["variables"] == [RESTA]


def test_actualizar_clientes_desde_un_archivo_no_la_borra():
    ficha = almacen.cliente(crear([RESTA])["cliente_id"])
    traido = {"nombre": "PRUEBA SRL", "cuit": CUIT, "categoria": None, "avisos": [], "jurisdicciones": {901: {"coeficiente": 0.5}, 906: {"coeficiente": 0.5}}}
    _, datos, _ = clientes_archivo.combinar(traido, [ficha])
    assert datos["jurisdicciones"][1]["variables"] == [RESTA]


def test_la_provision_tambien_la_toma(monkeypatch):
    ficha = almacen.cliente(crear([RESTA])["cliente_id"])
    dato = {"ventas": leer("ventas.xlsx", ventas()).ventas, "provincias": leer("p.xlsx", por_provincia()).provincias}
    monkeypatch.setattr(provision, "bajados", lambda periodo: {ficha["id"]: dato})
    c = provision.bloque(ficha, "2026-10")
    assert c["anticipo"] == 1800 + 1260 and "restó" in c["avisos"][0]


def test_rearmar_vuelve_a_la_ficha_y_deja_los_archivos():
    liq = crear([RESTA])
    antes = api.get(f"/api/liquidaciones/{liq['id']}").json()
    manual = {k: antes[k] for k in ("categoria", "sirtac", "jurisdicciones", "transporte", "iva")} | {"vencimiento": "2026-11-16"}
    manual["jurisdicciones"] = [{**j, "alicuota": 9, "ajuste_base": 500, "saldo_anterior": 77, "variables": [SUMA]} for j in antes["jurisdicciones"]]
    manual["iva"] = {**antes["iva"], "saldo_libre": 55, "ajuste_cf": 3, "compensaciones": 4}
    assert api.put(f"/api/liquidaciones/{liq['id']}/manual", json=manual).status_code == 200
    r = api.post(f"/api/liquidaciones/{liq['id']}/rearmar")
    assert r.status_code == 200, r.text
    nueva = r.json()
    chaco = next(j for j in nueva["jurisdicciones"] if j["codigo"] == 906)
    assert (chaco["alicuota"], chaco["ajuste_base"], chaco["variables"][0]["signo"]) == (3.5, 0, "resta")
    # Sin DDJJ ni mes anterior de dónde sacarlos, los saldos cargados a mano no se pierden.
    assert chaco["saldo_anterior"] == 77 and nueva["iva"]["saldo_libre"] == 55
    assert nueva["iva"]["ajuste_cf"] == nueva["iva"]["compensaciones"] == 0
    assert nueva["vencimiento"] == "2026-11-16"
    guardada = almacen.liquidacion(liq["id"])
    assert guardada["archivos"] == liq["archivos"] and guardada["comprobantes"] == liq["comprobantes"]


def test_rearmar_toma_la_variable_nueva_de_la_ficha_y_el_saldo_declarado():
    liq = crear([RESTA])
    ficha = almacen.cliente(liq["cliente_id"])
    ficha["jurisdicciones"] = [{**j, "variables": []} for j in ficha["jurisdicciones"]]
    almacen.guardar_cliente({k: v for k, v in ficha.items() if k != "id"}, ficha["id"])
    liq["sifere"] = {"anterior": {"906": 123.0}, "presentado": {}}
    almacen.guardar_liquidacion(liq)
    almacen.rearmar_liquidacion(liq["id"])
    f = fila(almacen.liquidacion(liq["id"]))
    assert f["adicional"] == 0 and f["saldo_anterior"] == 123


def test_rearmar_lo_que_no_se_puede():
    liq = crear([])
    ficha = almacen.cliente(liq["cliente_id"])
    almacen.guardar_cliente({**{k: v for k, v in ficha.items() if k != "id"}, "jurisdicciones": []}, ficha["id"])
    r = api.post(f"/api/liquidaciones/{liq['id']}/rearmar")
    assert r.status_code >= 400 and "jurisdicciones" in r.text
    assert len(almacen.liquidacion(liq["id"])["jurisdicciones"]) == 2
    assert api.post("/api/liquidaciones/0123456789_2026-10/rearmar").status_code == 404
