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
