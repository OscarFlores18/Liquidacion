"""La proyección de IVA: la posición a un día del mes, con los saldos del mes anterior."""

import io

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import almacen, calculo, proyeccion
from app.main import app

api = TestClient(app)
CUIT = "30712345671"


def comprobante(fecha, iva):
    return {"fecha": fecha, "tipo": "Factura", "numero": "A-1-1", "nombre": "X", "cuit": "30500000015",
            "neto": {"21": round(iva / 0.21, 2)}, "iva": {"21": iva}, "no_gravado": 0, "total": round(iva / 0.21 + iva, 2)}


def percepcion(fecha, importe, clase="xubio_retper"):
    return {"clase": clase, "origen": "xubio" if clase == "xubio_retper" else "organismo", "tipo": "percepcion", "impuesto": "IVA",
            "fecha": fecha, "cuit": "30500000015", "nombre": "X", "numero": "1", "importe": importe}


def crear(periodo="2026-11", tecnico=150.25, libre=2500.75, movimientos=None, categoria="ri"):
    cliente = next(iter(almacen.clientes()), None) or almacen.guardar_cliente(
        {"nombre": "PRUEBA SRL", "cuit": CUIT, "categoria": categoria, "jurisdicciones": [{"codigo": 901, "coeficiente": 1, "alicuota": 3}]})
    liq = almacen.crear_liquidacion(cliente["id"], periodo)
    liq["iva"].update(saldo_tecnico=tecnico, saldo_libre=libre)
    liq["comprobantes"].update(ventas=[comprobante(f"{periodo}-05", 800000.50), comprobante(f"{periodo}-20", 1000)],
                               compras=[comprobante(f"{periodo}-06", 600000.25), comprobante(f"{periodo}-21", 400)])
    liq["movimientos"] = movimientos if movimientos is not None else [percepcion(f"{periodo}-07", 1200), percepcion(f"{periodo}-22", 100)]
    liq["archivos"] = [{"clase": c, "nombre": c, "cantidad": 1, "cargado": f"{periodo}-15T10:00:00"} for c in ("ventas", "compras", "xubio_retper")]
    return almacen.guardar_liquidacion(liq)


def renglon(p, nombre):
    return float(next(r["importe"] for r in p["renglones"] if r["nombre"] == nombre))


def test_la_percepcion_y_los_saldos_anteriores_descuentan():
    p = proyeccion.calcular(crear(), "2026-11-10")
    assert renglon(p, "IVA Saldo técnico a favor de la ARCA") == 199850
    assert renglon(p, "Percepción de IVA Sufrida") == -1200
    assert renglon(p, "IVA Saldo del impuesto a favor de la ARCA") == 196149.25
    assert not p["vieja"] and p["fuente"] == "Xubio" and p["cantidad"] == {"ventas": 1, "compras": 1}


def test_a_fin_de_mes_da_lo_mismo_que_la_liquidacion():
    liq = crear(movimientos=[percepcion("2026-11-07", 1200, "arca"), percepcion("2026-11-07", 9999)])
    p = proyeccion.calcular(liq, "2026-11-30")
    assert p["iva"] == calculo.calcular(liq)["iva"] and p["fuente"] == "ARCA"
    assert p["vieja"]  # Se bajó el 15.


def test_lo_que_sobra_queda_a_favor():
    p = proyeccion.calcular(crear(libre=2000000), "2026-11-10")
    # Como en Xubio: lo que queda a favor del cliente va en negativo, y no hay nada para ARCA.
    assert renglon(p, "IVA Saldo a Favor de Libre Disponibilidad del Período") == -1801350 and p["a_favor"] == 1801350
    assert renglon(p, "IVA Saldo del impuesto a favor de la ARCA") == 0


def test_ofrece_el_saldo_del_mes_anterior():
    crear("2026-10", tecnico=0, libre=20000000)
    liq = crear("2026-11", tecnico=0, libre=0)
    (previo,) = proyeccion.calcular(liq)["saldos"]
    assert previo["periodo"] == "2026-10" and previo["saldo_libre"] > 0 and not previo["completo"]


def abrir(liq):
    r = api.post("/api/proyecciones", json={"cliente_id": liq["cliente_id"], "periodo": liq["periodo"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_va_aparte_de_la_liquidacion():
    liq = crear()
    p = abrir(liq)
    url = f"/api/proyecciones/{p['id']}"
    assert p["hasta"] == "2026-11-15"  # El día en que se bajaron los datos.
    for dia in ("2026-12-01", "2026-11-31", "x"):
        assert api.put(url, json={"hasta": dia}).status_code == 400
    p = api.put(url, json={"hasta": "2026-11-10", "saldo_libre": 0}).json()
    assert (p["hasta"], p["saldo_libre"], p["saldo_tecnico"]) == ("2026-11-10", 0, 150.25) and renglon(p, "IVA Saldo del impuesto a favor de la ARCA") == 198650
    h = openpyxl.load_workbook(io.BytesIO(api.get(f"{url}/excel").content)).active
    assert ("IVA Saldo del impuesto a favor de la ARCA", 198650) in [(f[0].value, f[3].value) for f in h.iter_rows(max_col=4)]
    # Al pie, destacado, si paga o le queda a favor.
    assert [(f[2].value, f[2].font.b, f[2].font.color.rgb) for f in h.iter_rows() if f[0].value == "Tiene que pagar de IVA"] == [(198650, True, "00B42318")]
    # La vista previa es esa misma hoja.
    previa = {c["ref"]: c["v"] for f in p["hoja"]["filas"] for c in f if c.get("ref")}
    assert previa and all((v or None) == (h[ref].value or None) for ref, v in previa.items())
    # En el historial sale con el día de los datos; el mes liquidado no se tocó y sigue siendo uno solo.
    (x,) = [y for y in api.get("/api/proyecciones").json() if y["id"] == p["id"]]
    assert x["cargada"] and (x["hasta"], x["a_pagar"], x["a_favor"]) == ("2026-11-10", 198650, 0)
    assert almacen.liquidacion(liq["id"]) == liq and not any(y["id"].startswith("proy") for y in api.get("/api/liquidaciones").json())
    assert abrir(liq)["hasta"] == "2026-11-10"  # Abrir de nuevo no la pisa.
    assert api.delete(url).status_code == 204 and api.get(url).status_code == 404 and almacen.liquidacion(liq["id"]) == liq
    assert api.delete(f"/api/proyecciones/{liq['id']}").status_code == 404


def test_arranca_del_saldo_de_xubio_salvo_que_se_elija_otro():
    crear("2026-10", tecnico=0, libre=0)  # Al mes anterior le falta ARCA: todavía no manda.
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    p["avisos"] = [{"archivo": "x", "texto": "Xubio: aviso inventado."}]
    almacen.aplicar_saldos_iva(p, 150.25, 2500.75)
    almacen.guardar_liquidacion(p)
    url = f"/api/proyecciones/{p['id']}"
    r = api.get(url).json()
    assert (r["saldo_tecnico"], r["saldo_libre"]) == (150.25, 2500.75) and renglon(r, "IVA Saldo a Favor del período anterior") == -150.25
    assert r["avisos"] == ["aviso inventado."] and r["sin_impuesto"] == []
    api.put(url, json={"saldo_tecnico": 0, "saldo_libre": 0})
    p = almacen.liquidacion(p["id"])
    almacen.aplicar_saldos_iva(p, 150.25, 2500.75)
    assert p["iva"]["saldo_libre"] == 0


def test_el_mes_anterior_liquidado_aca_le_gana_a_xubio():
    octubre = crear("2026-10", tecnico=0, libre=0)  # Cerró con IVA a pagar: no pasa nada a favor.
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    url = f"/api/proyecciones/{p['id']}"
    almacen.aplicar_saldos_iva(p, 150.25, 2500.75)
    almacen.guardar_liquidacion(p)
    r = api.get(url).json()
    assert (r["saldo_tecnico"], r["saldo_libre"], r["saldo_de"]) == (150.25, 2500.75, "xubio")
    # Al completarse octubre manda su cierre, también en una proyección que ya estaba hecha.
    octubre["archivos"].append({"clase": "arca", "nombre": "arca", "cantidad": 1, "cargado": "2026-11-02T10:00:00"})
    almacen.guardar_liquidacion(octubre)
    r = api.get(url).json()
    assert (r["saldo_tecnico"], r["saldo_libre"], r["saldo_de"]) == (0, 0, "liquidacion")
    assert renglon(r, "IVA Saldo a Favor del período anterior") == renglon(r, "IVA Saldo a Favor de Libre Disponibilidad del Período Anterior") == 0
    assert [(s["origen"], s["saldo_libre"]) for s in r["saldos"]] == [("liquidacion", 0), ("xubio", 2500.75)]  # El de Xubio queda para comparar.
    assert almacen.aplicar_saldos_iva(almacen.liquidacion(p["id"]), 1, 2) == ["saldos de IVA del mes anterior (quedaron los de tu liquidación)"]
    # Lo que escribe la persona le gana a todo, y el otro casillero queda como se veía.
    r = api.put(url, json={"saldo_libre": 10}).json()
    assert (r["saldo_tecnico"], r["saldo_libre"], r["saldo_de"]) == (0, 10, "mano")


def test_no_crea_el_mes_y_vacia_aparece_sin_datos():
    cliente = crear()["cliente_id"]
    p = abrir({"cliente_id": cliente, "periodo": "2026-09"})
    assert not any(y["periodo"] == "2026-09" for y in api.get("/api/liquidaciones").json())
    (x,) = [y for y in api.get("/api/proyecciones").json() if y["id"] == p["id"]]
    assert p["faltan"] and not x["cargada"] and x["a_pagar"] == x["a_favor"] == 0


def test_el_bot_va_solo_a_xubio_y_al_iva_de_arca(monkeypatch):
    p = abrir(crear())
    pedidos = []
    monkeypatch.setattr(proyeccion.descargas, "iniciar", lambda id_, sitios: pedidos.append((id_, sitios)))
    assert p["sin_arca"] and api.post(f"/api/proyecciones/{p['id']}/traer").status_code == 200
    api.put(f"/api/clientes/{p['cliente_id']}/claves/arca", json={"usuario": "20", "clave": "x"})
    api.post(f"/api/proyecciones/{p['id']}/traer")
    assert pedidos == [(p["id"], ["xubio"]), (p["id"], ["xubio", "arca_iva"])]


def test_el_monotributista_no_tiene():
    liq = crear(categoria="mono")
    r = api.post("/api/proyecciones", json={"cliente_id": liq["cliente_id"], "periodo": "2026-11"})
    assert r.status_code == 400 and "monotributista" in r.json()["detail"]


POSICION = """<?xml version="1.0"?><root><dataset><data><![CDATA[IVA Débito Fiscal,0.0000,-8,11,IVA_DEBITO_FISCAL;Percepción de IVA Sufrida,-1310.4000,-19,22,PERCEPCION_DE_IVA_SUFRIDA;IVA Saldo a Favor del periodo anterior,-150.2500,-100,13,IVA_SALDO_PERIODO_ANTERIOR;IVA Saldo a Favor de Libre Disponibilidad del Periodo Anterior,{libre},-103,23,IVA_SALDO_FAVOR_DISPONIBILIDAD_PERIODO;IVA Saldo a Favor de Libre Disponibilidad del Periodo,-2500.7500,-104,24,IVA_SALDO_FAVOR_DISPONIBILIDAD]]></data></dataset></root>"""


def test_los_saldos_que_dice_xubio():
    from app.bots.comun import FalloBot
    from app.bots.xubio import leer_posicion
    assert leer_posicion(POSICION.replace("{libre}", "-980.0000")) == (150.25, 980)
    assert leer_posicion(POSICION.replace("{libre}", "0")) == (150.25, 0)
    with pytest.raises(FalloBot):
        leer_posicion("<root><error/></root>")


def test_los_saldos_de_xubio_no_pisan_otros_mejores():
    liq = crear("2026-11", tecnico=0, libre=0)
    almacen.aplicar_saldos_iva(liq, 150.25, 980)
    assert (liq["iva"]["saldo_tecnico"], liq["iva"]["saldo_libre"]) == (150.25, 980)
    # Si Xubio cambió, se actualiza; si la persona escribió otro, queda el suyo.
    almacen.aplicar_saldos_iva(liq, 150.25, 3000)
    assert liq["iva"]["saldo_libre"] == 3000
    liq["iva"]["saldo_libre"] = 10
    almacen.aplicar_saldos_iva(liq, 150.25, 4000)
    assert liq["iva"]["saldo_libre"] == 10 and [s["saldo_libre"] for s in proyeccion.calcular(liq)["saldos"]] == [4000]
    # Con el mes anterior liquidado acá, manda ese.
    crear("2026-12", tecnico=0, libre=0)
    diciembre = almacen.liquidacion(f"{liq['cliente_id']}_2026-12")
    almacen.aplicar_saldos_iva(diciembre, 1, 2)
    assert diciembre["iva"]["saldo_libre"] == 0 and [s["origen"] for s in proyeccion.calcular(diciembre)["saldos"]] == ["liquidacion", "xubio"]


def test_solo_el_bot_de_la_proyeccion_trabaja_a_la_vista(monkeypatch):
    from app import descargas

    vistos = []
    monkeypatch.setattr(descargas, "_cuenta", lambda *_: ("u", "c"))
    monkeypatch.setattr(descargas, "correr", lambda pedido, tarea: vistos.append(pedido.visible))
    liq = crear()
    for id_ in (abrir(liq)["id"], liq["id"]):
        descargas._un_sitio("xubio", almacen.liquidacion(id_), almacen.cliente(liq["cliente_id"]))
    assert vistos == [True, False]


def test_no_se_puede_elegir_un_dia_que_todavia_no_llego(monkeypatch):
    class Hoy(proyeccion.date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 20)

    monkeypatch.setattr(proyeccion, "date", Hoy)
    p = abrir(crear())
    url = f"/api/proyecciones/{p['id']}"
    assert (p["fin"], p["tope"]) == ("2026-11-30", "2026-11-20")
    r = api.put(url, json={"hasta": "2026-11-21"})
    assert r.status_code == 400 and "20/11/2026" in r.json()["detail"]
    assert api.put(url, json={"hasta": "2026-11-20"}).json()["hasta"] == "2026-11-20"
    # Una fecha que se haya guardado antes de este límite se muestra como hoy.
    doc = almacen.liquidacion(p["id"])
    doc["hasta"] = "2026-11-30"
    almacen.guardar_liquidacion(doc)
    assert api.get(url).json()["hasta"] == "2026-11-20"


def test_la_proyeccion_no_baja_ventas_por_provincia(monkeypatch):
    from contextlib import nullcontext

    from app import descargas
    from app.bots import xubio

    pasos = []
    monkeypatch.setattr(descargas, "_cuenta", lambda *_: ("u", "c"))
    monkeypatch.setattr(descargas, "correr", lambda pedido, tarea: tarea())
    monkeypatch.setattr(xubio, "navegador", lambda pedido: nullcontext())
    monkeypatch.setattr(xubio, "_entrar", lambda *_: None)
    monkeypatch.setattr(xubio, "_elegir_empresa", lambda *_: None)
    monkeypatch.setattr(xubio.Pedido, "intentar", lambda self, que, *_: pasos.append(que))
    liq = crear()
    cliente = {"id": liq["cliente_id"], "nombre": "PRUEBA SRL", "cuit": "30712345671"}
    descargas._un_sitio("xubio", {**liq, "id": "proy_x_2026-11"}, cliente)
    assert pasos == ["Libro IVA Ventas", "Libro IVA Compras", "Retenciones y Percepciones", "Posición IVA"]
    pasos.clear()
    descargas._un_sitio("xubio", {**liq, "id": "x_2026-11"}, cliente)
    assert "Ventas por Provincia" in pasos and len(pasos) == 5


# --- El saldo de la declaración presentada en ARCA ---

DECLARACION = [["Total del débito fiscal del período", "$ 1.000,00"], ["Total del crédito fiscal del período", "$ 400,00"],
               ["Saldo técnico a favor del contribuyente del período anterior", "$ 0,00"], ["Saldo técnico a favor de ARCA", "$ 600,00"],
               ["Saldo técnico a favor de ARCA", "$ 600,00"], ["Saldo a favor de libre disponibilidad del período anterior neto de usos", "$ 5.000,00"],
               ["Total de retenciones, percepciones y pagos a cuenta neto de restituciones", "$ 700,00"],
               ["Saldo de libre disponibilidad a favor del contribuyente del período", "$ 5.100,00"]]


def test_lee_los_saldos_de_la_declaracion():
    from app.bots.arca_iva import leer_declaracion
    from app.bots.comun import FalloBot
    assert leer_declaracion(DECLARACION) == {"tecnico": 0, "libre": 5100}
    a_favor = [["Total del débito fiscal del período", "$ 100,00"], ["Total del crédito fiscal del período", "$ 400,00"],
               ["Saldo técnico a favor del contribuyente del período anterior", "$ 50,00"], ["Saldo técnico a favor del contribuyente del período", "$ 350,00"]]
    assert leer_declaracion(a_favor) == {"tecnico": 350, "libre": 0}
    # Un saldo que tendría que estar y no se encuentra no se da por cero.
    for incompleta in (DECLARACION[:-1], a_favor[:-1], []):
        with pytest.raises(FalloBot):
            leer_declaracion(incompleta)


def test_lo_que_se_le_resto_es_lo_declarado_menos_el_saldo_final():
    from app.bots.arca_iva import comparar
    declaracion = {"periodo": "2026-11", "presentada": "2026-12-18", "tecnico": 0.0, "libre": 5100.0}
    assert comparar(declaracion, 3999.5) == {**declaracion, "disponible": 3999.5, "compensado": 1100.5}
    assert comparar(declaracion, 0.0)["compensado"] == 5100
    assert comparar(declaracion, 5100)["compensado"] == 0
    assert comparar(declaracion, 6000)["disponible"] is None  # Más de lo declarado: no se usa.


def test_el_saldo_disponible_tiene_que_sumar_el_total():
    from app.bots.arca_iva import saldo_disponible
    pantalla = "ESTABLECIMIENTO\n00 al 99\nSALDO A FAVOR\n$\n1.300,50\nUSD\n0,00\nDEUDAS\n$\n9,00"
    ganancias, iva = (f" {n} \nSaldo a Favor de Libre Disponibilidad del Periodo\nTotal: $ {i}\nSelección: $ 0,00" for n, i in (("GANANCIAS SOCIEDADES", "300,50"), ("IVA", "1.000,00")))
    assert saldo_disponible(pantalla, [ganancias, iva]) == 1000
    # Con la lista a medio cargar no se da por cero.
    assert saldo_disponible(pantalla, [ganancias]) is None and saldo_disponible(pantalla, []) is None
    assert saldo_disponible(pantalla.replace("1.300,50", "300,50"), [ganancias]) == 0


def test_la_proyeccion_usa_el_saldo_de_arca_y_muestra_la_compensacion():
    octubre = crear("2026-10", tecnico=0, libre=0)
    octubre["archivos"].append({"clase": "arca", "nombre": "arca", "cantidad": 1, "cargado": "2026-11-02T10:00:00"})
    almacen.guardar_liquidacion(octubre)
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    url = f"/api/proyecciones/{p['id']}"
    datos = {"periodo": "2026-10", "presentada": "2026-11-18", "tecnico": 0.0, "libre": 5100.0, "disponible": 3999.5, "compensado": 1100.5}
    almacen.aplicar_iva_arca(p, datos)
    almacen.guardar_liquidacion(p)
    r = api.get(url).json()
    assert (r["saldo_tecnico"], r["saldo_libre"], r["saldo_de"]) == (0, 3999.5, "arca") and r["arca"]["compensado"] == 1100.5
    assert renglon(r, "IVA Saldo a Favor de Libre Disponibilidad del Período Anterior") == -3999.5
    hoja = {f[0].value: f[3].value for f in openpyxl.load_workbook(io.BytesIO(api.get(f"{url}/excel").content)).active.iter_rows(max_col=4)}
    assert (hoja["Saldo a favor (Portal IVA)"], hoja["Se le restó (lo que debía de meses anteriores)"], hoja["Saldo a favor final (Cuentas Tributarias)"]) == (5100, -1100.5, 3999.5)
    frases = ["Tenía $ 5.100,00 a favor, pero se usaron $ 1.100,50 para compensar deudas anteriores.", "Le quedan $ 3.999,50 a favor."]
    assert r["arca"]["explicacion"] == frases and set(frases) <= set(hoja)
    almacen.aplicar_iva_arca(p, {**datos, "disponible": 0.0, "compensado": 5100.0})
    assert proyeccion.calcular(p)["arca"]["explicacion"][1] == "No le queda saldo a favor."
    # Sin poder mirar Cuentas Tributarias va lo declarado; lo escrito a mano le gana; el de otro mes no se usa.
    almacen.aplicar_iva_arca(p, {**datos, "disponible": None, "compensado": 0.0})
    assert proyeccion.calcular(p)["iva"]["libre_anterior"] == 5100
    assert api.put(url, json={"saldo_libre": 10}).json()["saldo_de"] == "mano"
    almacen.aplicar_iva_arca(p, {**datos, "periodo": "2026-09"})
    assert proyeccion.calcular(p)["saldo_de"] == "liquidacion"


def test_dice_de_que_factura_es_lo_que_no_se_desconto():
    from app import lectores

    libro = openpyxl.Workbook()
    for f in (["Fecha", "Cuenta", "Concepto", "Comprobante", "Fecha Retención", "Comprobante Retención", "Organización", "CUIT", "Modo", "Base Imponible", "Importe"],
              ["03/11/2026", "Otras Percepciones Sufridas", "Otras Percepciones", "A-1-10", "03/11/2026", None, "UNO SA", "30-50000001-5", "Sufrida", 1000, 60.5],
              ["04/11/2026", "Otras Percepciones Sufridas", "Otras Percepciones", "A-1-11", "04/11/2026", None, "DOS SA", "30-50000001-5", "Sufrida", 90000, 5100.1],
              ["05/11/2026", "Retención Cargas Sociales Sufrida", "Servicios Sociales", "X-1-12", "05/11/2026", "9", "TRES SA", "30-50000001-5", "Sufrida", 25, 0.25]):
        libro.active.append(f)
    crudo = io.BytesIO()
    libro.save(crudo)
    nombre = "Xubio - Informe de Retenciones y Percepciones.xlsx"
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    a_pagar = proyeccion.calcular(p)["iva"]["a_pagar"] + 1200  # El informe nuevo reemplaza la percepción que había.
    almacen.incorporar(p, nombre, lectores.leer(nombre, crudo.getvalue()), almacen.guardar_original(p, nombre, crudo.getvalue()))
    esperado = [("2026-11-04", "DOS SA", "A-1-11", 5100.1), ("2026-11-03", "UNO SA", "A-1-10", 60.5)]
    # También en una proyección hecha antes, que solo había guardado el concepto y el importe.
    viejo = {**p, "avisos": [{"archivo": nombre, "texto": "Xubio: no se reconoció el concepto «Otras Percepciones» (60.50)."},
                                {"archivo": "otro.xlsx", "texto": "Xubio: aviso de otro archivo."}]}
    for doc, otros in ((p, []), (viejo, ["aviso de otro archivo."])):
        r = proyeccion.ver(doc)
        assert [(x["fecha"], x["nombre"], x["numero"], x["importe"]) for x in r["sin_impuesto"]] == esperado
        assert r["sin_impuesto_total"] == 5160.6 and r["avisos"] == otros
        assert r["iva"]["a_pagar"] == a_pagar  # Se avisa, pero no se descuenta.


def test_si_arca_vuelve_a_pedir_la_clave_se_abre_de_nuevo(monkeypatch):
    from app.bots import arca_iva
    from app.bots.comun import FalloBot, Pedido

    class Hoja:
        def __init__(self, que):
            self.que, self.cerrada = que, False

        def close(self):
            self.cerrada = True

        def bring_to_front(self):
            pass

        def locator(self, _):
            return self

        first = property(lambda self: self)

    def probar(*aperturas):
        hojas = [Hoja(q) for q in aperturas]
        cola = iter(hojas)
        monkeypatch.setattr(arca_iva, "_servicio", lambda page, nombre: next(cola))
        # Con dos opciones se mira si abrió o pide ingresar; con una, si el ingreso era solo de paso.
        monkeypatch.setattr(arca_iva, "esperar_alguno", lambda hoja, pedido, *op, segundos=60: {"bien": 0, "ingreso": 1 if len(op) == 2 else None, "nada": None}[hoja.que])
        monkeypatch.setattr(arca_iva, "_elegido", lambda hoja: "30712345671")
        monkeypatch.setattr(arca_iva, "_abrir_en_sct", lambda hoja, *_: "marco")
        pedido = Pedido(cliente="PRUEBA", cuit="30712345671", periodo="2026-11", usuario="u", clave="c")
        try:
            return arca_iva._abrir_opcion(Hoja("portal"), pedido, "Compensación", "compensaciones")[0] is hojas[-1], [h.cerrada for h in hojas]
        except FalloBot as e:
            return str(e), [h.cerrada for h in hojas]

    assert probar("ingreso", "nada", "bien") == (True, [True, True, False])
    # A la tercera se avisa, y la última queda abierta para la foto.
    texto, cerradas = probar("ingreso", "ingreso", "ingreso")
    assert "volvió a pedir la clave" in texto and cerradas == [True, True, False]


def test_el_pie_dice_si_paga_o_le_queda_a_favor():
    def pie(a_pagar, a_favor):
        return proyeccion.resultado({"iva": {"a_pagar": a_pagar}, "a_favor": a_favor})
    assert pie(10, 0) == ("Tiene que pagar de IVA", 10, "pagar") and pie(0, 5) == ("Tiene IVA a favor", 5, "favor")
    assert pie(0, 0) == ("No tiene que pagar IVA", 0, "favor")


def test_las_ventas_y_las_compras_se_cortan_en_la_fecha():
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    base = {**p["comprobantes"]["ventas"][0], "neto": {"21": 1000.0}, "iva": {"21": 210.0}, "no_gravado": 0.0, "total": 1210.0}
    for libro in ("ventas", "compras"):
        p["comprobantes"][libro] = [{**base, "fecha": f"2026-11-{d}"} for d in ("05", "10", "11")]
    r = proyeccion.calcular(p, "2026-11-10")
    assert (r["iva"]["debito"], r["iva"]["credito"], r["cantidad"]) == (420, 420, {"ventas": 2, "compras": 2})


def test_lo_que_no_se_desconto_tambien_se_corta_en_la_fecha():
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    p["avisos"] = [{"archivo": "x", "texto": d, "dato": {"fecha": d, "nombre": "INVENTADA", "numero": "1", "concepto": "Otras", "importe": i}}
                   for d, i in (("2026-10-30", 5.0), ("2026-11-10", 10.0), ("2026-11-28", 100.0))]
    assert proyeccion._sin_descontar(p, "2026-11-15")["sin_impuesto_total"] == 15
    assert len(proyeccion._sin_descontar(p, "2026-11-30")["sin_impuesto"]) == 3


def test_con_un_mes_posterior_presentado_no_mira_cuentas_tributarias(monkeypatch):
    """No es una falla: ARCA solo muestra el saldo de hoy. Se guarda para explicarlo en la pantalla."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from app.bots import arca_iva
    datos = {"periodo": "2026-10", "presentada": "2026-11-18", "tecnico": 0.0, "libre": 5100.0, "disponible": None, "compensado": 0.0}
    pedido = SimpleNamespace(iva_arca=dict(datos), problemas=[], avisar=lambda _: None)
    monkeypatch.setattr(arca_iva, "navegador", lambda _: nullcontext("pagina"))
    monkeypatch.setattr(arca_iva, "_entrar", lambda *_: None)
    monkeypatch.setattr(arca_iva, "_portal_iva", lambda *_: False)
    monkeypatch.setattr(arca_iva, "_cuentas", lambda *_: pytest.fail("no tiene que abrir Cuentas Tributarias"))
    arca_iva.bajar(pedido)
    assert pedido.iva_arca["posterior"] and pedido.problemas == []
    p = almacen.liquidacion(abrir(crear("2026-11", tecnico=0, libre=0))["id"])
    almacen.aplicar_iva_arca(p, pedido.iva_arca)
    assert proyeccion.ver(p)["arca"]["posterior"] and proyeccion.ver(p)["saldo_libre"] == 5100
