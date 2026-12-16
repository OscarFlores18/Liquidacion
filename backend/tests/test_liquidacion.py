import io
import json
import time
import zipfile
from decimal import Decimal

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import calculo, descargas
from app.bots.xubio import parecido
from app.lectores import ArchivoInvalido, Lectura, NoHaceFalta, _leer_sircreb, _leer_sirtac_pdf, fecha, leer, numero
from app.main import app
from conftest import fila_libro, libro_iva, papel

api = TestClient(app)


def liquidacion(**cambios):
    base = {
        "periodo": "2026-10", "vencimiento": None, "fecha_pago": None, "archivos": [], "movimientos": [],
        "jurisdicciones": [{"codigo": 901, "coeficiente": 0.6, "alicuota": 3}, {"codigo": 902, "coeficiente": 0.4, "alicuota": 1.5}],
        "transporte": {"base": 0, "alicuota": 2}, "iva": {},
        "comprobantes": {"ventas": [comprobante(100000, 21000)], "compras": [comprobante(40000, 8400)]},
    }
    return {**base, **cambios}


def comprobante(neto, iva, alicuota="21", **cambios):
    return {"fecha": "2026-10-05", "tipo": "Factura", "numero": "A-1", "nombre": "X", "cuit": "30500000015", "condicion": "",
            "neto": {alicuota: neto}, "iva": {alicuota: iva}, "no_gravado": 0, "total": neto + iva, **cambios}


def movimiento(clase, impuesto, importe, tipo="percepcion", origen="organismo", cuit="30500000015"):
    return {"clase": clase, "origen": origen, "tipo": tipo, "impuesto": impuesto, "fecha": "2026-10-07", "cuit": cuit,
            "nombre": "X", "numero": "1", "importe": importe}


# --- Cálculo ------------------------------------------------------------------------


def test_iibb_reparte_por_coeficiente_y_descuenta():
    r = calculo.calcular(liquidacion(movimientos=[
        movimiento("agip_per", 901, 45), movimiento("arba_per", 902, 30), movimiento("arba_banc", 902, 700, "recaudacion")]))
    caba, pba = r["iibb"]["filas"]
    assert (caba["imponible"], caba["impuesto"], caba["a_pagar"]) == (60000, 1800, 1755)
    assert (pba["impuesto"], pba["a_pagar"], pba["a_favor"]) == (600, 0, 130)
    assert r["asiento_iibb"]["balancea"]


def test_la_base_de_transporte_no_tributa_dos_veces():
    r = calculo.calcular(liquidacion(transporte={"base": 10000, "alicuota": 2}))
    caba = r["iibb"]["filas"][0]
    # 60 % de 90.000 al 3 % + 60 % de 10.000 al 2 %
    assert caba["impuesto"] == 1620 + 120


@pytest.mark.parametrize("iva,pagar,tecnico,libre", [
    ({}, 12600, 0, 0),
    ({"ajuste_cf": 0.01}, Decimal("12599.99"), 0, 0),
    ({"saldo_tecnico": 20000, "saldo_libre": 50}, 0, 7400, 50),  # el 1er párrafo solo absorbe débito
    ({"saldo_libre": 20000}, 0, 0, 7400),
    ({"saldo_libre": 600, "compensaciones": 1000}, 11000, 0, 0),
])
def test_iva_respeta_los_dos_parrafos(iva, pagar, tecnico, libre):
    r = calculo.calcular(liquidacion(iva=iva))
    assert (r["iva"]["a_pagar"], r["iva"]["saldo_tecnico"], r["iva"]["saldo_libre"]) == (pagar, tecnico, libre)
    assert r["asiento_iva"]["balancea"]


def test_sircreb_y_arba_son_el_mismo_dinero():
    r = calculo.calcular(liquidacion(movimientos=[
        movimiento("arba_banc", 902, 200, "recaudacion"), movimiento("sircreb", 902, 200, "recaudacion"),
        movimiento("sircreb", 901, 80, "recaudacion")]))
    assert [f["recaudaciones"] for f in r["iibb"]["filas"]] == [80, 200]


def test_interes_por_mora():
    r = calculo.calcular(liquidacion(vencimiento="2026-11-13", fecha_pago="2026-11-23"))
    assert r["iibb"]["dias_mora"] == 10
    assert r["iibb"]["filas"][1]["interes"] == 3  # 600 × 0,0005 × 10


def test_controles_avisan_lo_que_esta_mal():
    r = calculo.calcular(liquidacion(
        jurisdicciones=[{"codigo": 901, "coeficiente": 0.6, "alicuota": 0}],
        comprobantes={"ventas": [comprobante(100, 21), comprobante(100, 21), comprobante(100, 5, numero="A-2", fecha="2026-09-30")],
                      "compras": []},
        movimientos=[movimiento("arba_per", 902, 10)]))
    titulos = " | ".join(c["titulo"] for c in r["controles"] if c["nivel"] != "ok")
    for parte in ("no suman 1", "Falta la alícuota", "fecha de otro mes", "repetidos", "IVA no coincide", "902 Buenos Aires", "Compras"):
        assert parte in titulos


# --- Lectores ------------------------------------------------------------------------


@pytest.mark.parametrize("texto,valor", [
    ("1.234,56", 1234.56), ("1,234.56", 1234.56), ("$ 1234.5", 1234.5), ("-1.234.567,00", -1234567), ("(10,5)", -10.5),
    ("123456,78", 123456.78), ("", None), ("A-1", None), (None, None)])
def test_numero(texto, valor):
    assert numero(texto) == valor


def test_fecha():
    assert fecha("31/10/2026") == fecha("2026-10-31") == fecha("20261031") == "2026-10-31"
    assert fecha("31/02/2026") is None


def test_papel_completo():
    lectura = leer("FO.xlsx", papel())
    assert len(lectura.ventas) == len(lectura.compras) == 1
    assert {(m["clase"], m["importe"]) for m in lectura.movimientos} == {
        ("xubio_retper", 45), ("xubio_retper", 70), ("agip_per", 45), ("arba_per", 30), ("arba_banc", 200), ("arca", 300)}
    p = lectura.papel
    assert p["periodo"] == "2026-10" and "09/2026" in lectura.avisos[0]
    assert p["jurisdicciones"] == [
        {"codigo": 901, "coeficiente": 0.6, "alicuota": 3.0, "ajuste_base": 0.0, "saldo_anterior": 500.0},
        {"codigo": 902, "coeficiente": 0.4, "alicuota": 1.5, "ajuste_base": 0.0, "saldo_anterior": 0.0}]
    assert p["iva"] == {"ajuste_cf": 0.01, "saldo_tecnico": 100.0, "saldo_libre": 50.0, "compensaciones": 0.0}


def test_zip_de_arba():
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("30712345671CP102026.TXT", "30500000015;2026-10-07;F;A;00001; ;55555; ; ; ;1500.25\n")
        z.writestr("30712345671CB102026.TXT", "30500000031;2026-10-01; ; ;00000;111111111111111111111;0; ; ;2;2500.75\n")
        z.writestr("30712345671CR102026.TXT", "")
    lectura = leer("ARBA - descarga.zip", salida.getvalue())
    assert lectura.clases == {"arba_per", "arba_banc", "arba_ret"}
    assert [m["importe"] for m in lectura.movimientos] == [1500.25, 2500.75]


def test_arba_de_ancho_fijo():
    """El formato que baja hoy «Descarga para Importar» (datos inventados)."""
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as z:
        z.writestr("30712345671CP9202620261216.txt",
                   "0290230-50000001-523/09/20260000100000000000000000007FA000000001500,25\r\n"
                   "0290230-50000001-524/09/20260000100000000000000000008CA00000000-100,25\r\n"
                   "0290230-50000001-525/09/20260000100000000000000000009CA000000000050,00\r\n")
        z.writestr("30712345671CB9202620261216.txt", "0490230-50000003-12026/091111111111111111111111CCP000000002500,75\r\n")
    lectura = leer("ARBA - RP-30712345671-202609C.zip", salida.getvalue())
    assert lectura.clases == {"arba_per", "arba_banc"}
    assert [m["importe"] for m in lectura.movimientos] == [1500.25, -100.25, 50, 2500.75]
    primero, banco = lectura.movimientos[0], lectura.movimientos[-1]
    assert (primero["cuit"], primero["fecha"], primero["numero"]) == ("30500000015", "2026-09-23", "00001-00000007")
    assert banco["impuesto"] == 902 and banco["fecha"] == "2026-09-01"
    assert len(lectura.avisos) == 1 and "nota de crédito" in lectura.avisos[0]
    with pytest.raises(ArchivoInvalido, match="no se entiende"):
        leer("30712345671CP9202620261216.txt", b"0290230-50000001-523/09/2026XX\r\n")


def test_xubio_sircreb_y_ganancias():
    texto = ("Fecha;Cuenta;Concepto;Comprobante;Organización;CUIT;Modo;Importe\n"
             "30/09/2026;Retención Ingresos Brutos Sufrida;SIRCREB Buenos Aires;1;UNO;30500000015;Sufrida;10,50\n"
             "30/09/2026;Retención Ganancias Sufrida;Locación de Obras y/o Servicios;2;UNO;30500000015;Sufrida;20,50\n")
    lectura = leer("Xubio.csv", texto.encode("latin-1"))
    assert [(m["impuesto"], m["tipo"], m["importe"]) for m in lectura.movimientos] == [(902, "recaudacion", 10.5)]
    assert not lectura.avisos


def test_un_renglon_de_arba_que_no_se_entiende_frena():
    with pytest.raises(ArchivoInvalido, match="no se entiende"):
        leer("30712345671CP102026.TXT", b"30500000015;2026-10-07;F;A;1; ;1; ; ; ;10.00\nbasura;x;y\n")


def test_csv_de_agip_y_html_de_arca():
    agip = leer("AGIP.csv", "sep=;\nCUIT;Razon Social;Fecha Percepcion;N° Comprobante;Monto Percibido\n30500000015;UNO;07/10/2026;A1;1.045,50\n".encode("latin-1"))
    assert agip.clases == {"agip_per"} and agip.movimientos[0]["importe"] == 1045.5
    arca = leer("ARCA.xls", ("<table><tr><th>CUIT Agente Ret./Perc.</th><th>Impuesto</th><th>Descripción Operación</th><th>Importe Ret./Perc.</th></tr>"
                             "<tr><td>30500000015</td><td>216</td><td>RETENCION</td><td>99,10</td></tr>"
                             "<tr><td>30500000015</td><td>217</td><td>RETENCION</td><td>50,00</td></tr></table>").encode())
    assert arca.clases == {"arca_sire"} and [m["importe"] for m in arca.movimientos] == [99.1]
    assert "otro impuesto" in arca.avisos[0]


def test_sirtac():
    csv = "SIRTAC\nJurisdicción;Coeficiente;Monto Distribuido\n901 - CABA;0,55;10,50\n902 - Buenos Aires;0,45;8,25\nTotal;;18,75\n"
    lectura = leer("SIRTAC - x.csv", csv.encode())
    assert [(m["impuesto"], m["importe"]) for m in lectura.movimientos] == [(901, 10.5), (902, 8.25)]


DETALLE_ARBA = ("<table><tr><th>CUIT Agente</th><th>Razón Social</th><th>Fecha</th><th>Comprobante</th><th>Importe</th></tr>"
                "<tr><td>30-50000001-5</td><td>UNO</td><td>07/10/2026</td><td>A-1</td><td>1.030,50</td></tr>"
                "<tr><td></td><td></td><td></td><td>Total</td><td>1.030,50</td></tr></table>").encode()
TXT_ARBA = b"30500000015;2026-10-07;F;A;00001; ;1; ; ; ;1030.50\n"


def test_excel_de_ver_detalle_de_arba():
    for nombre in ("ARBA - Percepciones - PRUEBA - 102026.xls", "planillaDeducciones_30712345671_P.xls"):
        lectura = leer(nombre, DETALLE_ARBA)
        assert lectura.clases == {"arba_per"} and [m["importe"] for m in lectura.movimientos] == [1030.5]
    with pytest.raises(ArchivoInvalido, match="no se entiende"):
        leer("ARBA - Percepciones.xls", DETALLE_ARBA.replace(b"30-50000001-5", b"-"))


def test_recaudaciones_en_pdf():
    s = Lectura()
    _leer_sircreb("Distribución y coeficientes por Jurisdicción\n901 CAPITAL FEDERAL\n0,5500\n902 BUENOS AIRES 0,4500 $ 1.200,50\n"
                  "904 CORDOBA 0,10 $ 7,00\nJurisdicciones no incluídas 905 $ 99,00", s)
    assert [(m["impuesto"], m["importe"]) for m in s.movimientos if m["importe"] > 1] == [(902, 1200.5), (904, 7)]
    t = Lectura()
    _leer_sirtac_pdf("Distribución total por jurisdicción\n901 - CABA\n$ 10,50\n902 - Buenos Aires\nnull\n Total $ 10,50", t)
    assert [(m["impuesto"], m["importe"]) for m in t.movimientos] == [(901, 10.5)]


def test_los_que_no_hacen_falta():
    for nombre in ("AGIP - Percepciones - PRUEBA - 102026.txt", "Sifere Web - PRUEBA - retenciones - 102026.xlsx",
                   "Libro IVA Digital Ventas - PRUEBA.txt"):
        with pytest.raises(NoHaceFalta):
            leer(nombre, b"x")


def test_archivo_desconocido():
    for contenido in (b"hola", b"PK\x03\x04roto", b"%PDF-roto"):
        with pytest.raises(ArchivoInvalido):
            leer("cualquiera.xlsx", contenido)


def test_nombre_de_empresa_en_xubio():
    assert parecido("PRUEBA Y ASOCIADOS S.R.L.", "Prueba y Asociados SRL") == 1
    assert parecido("PRUEBA NORTE SRL", "OTRA EMPRESA SA") < 0.86


# --- API -----------------------------------------------------------------------------


def importar():
    r = api.post("/api/liquidaciones/importar", files={"archivo": ("FO.xlsx", papel())})
    assert r.status_code == 200, r.text
    return r.json()


def test_importar_el_papel_crea_cliente_y_liquidacion():
    liq = importar()
    assert liq["periodo"] == "2026-10" and liq["cuit"] == "30712345671"
    assert liq["resultado"]["iibb"]["filas"][0]["a_pagar"] == 1800 - 45 - 500
    assert liq["resultado"]["iva"]["a_pagar"] == 21000 - 8400.01 - 100 - 50 - 300
    assert len(api.get("/api/clientes").json()["clientes"]) == 1
    cruce = liq["resultado"]["cruces"][0]
    assert cruce["coinciden"] == 1 and [m["importe"] for m in cruce["solo_xubio"]] == [70]
    # Dos veces el mismo mes no pisa lo que ya está.
    assert api.post("/api/liquidaciones/importar", files={"archivo": ("FO.xlsx", papel())}).status_code == 400


def test_volver_a_cargar_un_libro_reemplaza():
    id_ = importar()["id"]
    libro = libro_iva("Cliente", [fila_libro("10/10/2026", "A-00001-00000002", 1000.0, 210.0)])
    for _ in range(2):
        liq = api.post(f"/api/liquidaciones/{id_}/archivos", files=[("archivos", ("IVA VENTAS.xlsx", libro))]).json()
        assert liq["resultado"]["ventas"]["neto"] == 1000
    otro = libro_iva("Cliente", [fila_libro("10/10/2026", "A-00001-00000003", 5.0, 1.05)])
    r = api.post(f"/api/liquidaciones/{id_}/archivos", files=[("archivos", ("a.xlsx", libro)), ("archivos", ("b.xlsx", otro))])
    assert r.status_code == 400 and "los dos" in r.json()["detail"]


def test_soltar_toda_la_carpeta_de_la_app_de_escritorio():
    id_ = importar()["id"]
    archivos = [("ARBA - Percepciones - P.txt", TXT_ARBA), ("ARBA - Percepciones - P.xls", DETALLE_ARBA), ("AGIP - Percepciones - P.txt", b"x")]
    url = f"/api/liquidaciones/{id_}/archivos"
    r = api.post(url, files=[("archivos", a) for a in archivos]).json()
    # El TXT y el Excel de ARBA traen lo mismo: se toma una sola vez.
    assert r["omitidos"] == [archivos[1][0], archivos[2][0]] and r["resultado"]["iibb"]["filas"][1]["percepciones"] == 1030.5
    archivos[1] = (archivos[1][0], DETALLE_ARBA.replace(b"1.030,50", b"9,00"))
    r = api.post(url, files=[("archivos", a) for a in archivos])
    assert r.status_code == 400 and "no dicen lo mismo" in r.json()["detail"]


def test_monotributista_tributa_sobre_el_total():
    r = calculo.calcular(liquidacion(categoria="mono"))
    assert r["base"] == 121000 and r["iibb"]["filas"][0]["imponible"] == 72600
    liq = importar()
    manual = {k: liq[k] for k in ("jurisdicciones", "transporte", "iva", "vencimiento", "fecha_pago")} | {"categoria": "mono"}
    assert api.put(f"/api/liquidaciones/{liq['id']}/manual", json=manual).json()["resultado"]["base"] == 121000
    h = openpyxl.load_workbook(io.BytesIO(api.get(f"/api/liquidaciones/{liq['id']}/excel").content)).worksheets[0]
    assert h["B8"].value == "='Ventas 102026'!V4"


def test_el_papel_de_otro_cliente_no_entra():
    id_ = importar()["id"]
    r = api.post(f"/api/liquidaciones/{id_}/archivos", files=[("archivos", ("FO.xlsx", papel(cuit="30-50000001-5")))])
    assert r.status_code == 400 and "otro CUIT" in r.json()["detail"]


def test_el_mes_siguiente_arranca_con_los_saldos():
    liq = importar()
    manual = {k: liq[k] for k in ("jurisdicciones", "transporte", "iva", "vencimiento", "fecha_pago")}
    manual["iva"] = {**manual["iva"], "saldo_tecnico": 20000}
    manual["jurisdicciones"][0]["saldo_anterior"] = 5000
    cambiada = api.put(f"/api/liquidaciones/{liq['id']}/manual", json=manual).json()
    nueva = api.post("/api/liquidaciones", json={"cliente_id": liq["cliente_id"], "periodo": "2026-11"}).json()
    assert nueva["jurisdicciones"][0]["saldo_anterior"] == cambiada["resultado"]["iibb"]["filas"][0]["a_favor"] == 3245
    assert nueva["iva"]["saldo_tecnico"] == cambiada["resultado"]["iva"]["saldo_tecnico"]


def test_excel_de_salida():
    id_ = importar()["id"]
    wb = openpyxl.load_workbook(io.BytesIO(api.get(f"/api/liquidaciones/{id_}/excel").content))
    assert wb.sheetnames == ["Liq 102026", "Ventas 102026", "Compras 102026", "Ret y Per", "Controles"]
    h = wb["Liq 102026"]
    assert h["B14"].value == 0.6 and h["O14"].value == 500 and h["C14"].value.startswith("=ROUND($B$8*B14")


def test_datos_invalidos_y_origen_ajeno():
    r = api.post("/api/clientes", json={"nombre": "X", "cuit": "30712345672"})
    assert r.status_code == 400 and "CUIT no es válido" in r.json()["detail"]
    assert api.get("/api/liquidaciones/..%2Fclientes").status_code == 404
    assert api.get("/api/liquidaciones", headers={"Origin": "https://otra.com"}).status_code == 403


def test_importar_config_y_no_devolver_claves(aislado):
    config = {"clientes": {"PRUEBA SRL": {"agip": {"cuit_login": "20123456786", "clave": "secreta-1", "cuit_representado": "30712345671"},
                                          "arba": {"cuit": "30712345671", "clave": "secreta-2"}}, "ROTO": {}}}
    r = api.post("/api/clientes/importar", files={"archivo": ("config.json", json.dumps(config))}).json()
    assert r == {"nuevos": 1, "total": 2, "omitidos": ["ROTO"]}
    texto = api.get("/api/clientes").text
    assert "secreta" not in texto and "secreta-1" in aislado.values()
    claves = json.loads(texto)["clientes"][0]["claves"]
    assert claves["agip"]["cargada"] and claves["arba"]["cargada"] and not claves["arca"]["cargada"]


def test_descarga_carga_lo_que_baja_el_bot(monkeypatch):
    liq = importar()
    libro = libro_iva("Cliente", [fila_libro("10/10/2026", "A-00001-00000002", 1000.0, 210.0)])

    def bajar(pedido):
        assert (pedido.desde, pedido.hasta, pedido.clave) == ("01/10/2026", "31/10/2026", "x")
        pedido.paso("Bajando")
        return [("Xubio - IVA Ventas.xlsx", libro)]

    def fallar(pedido):
        raise RuntimeError("fill('clave-secreta')")

    monkeypatch.setattr(descargas.xubio, "bajar", bajar)
    monkeypatch.setattr(descargas.arba, "bajar", fallar)
    url = f"/api/liquidaciones/{liq['id']}/descargar"
    assert "Falta cargar la clave de Xubio" in api.post(url, json={"sitios": ["xubio"]}).json()["detail"]
    api.put("/api/xubio", json={"usuario": "a@b.com", "clave": "x"})
    api.put(f"/api/clientes/{liq['cliente_id']}/claves/arba", json={"usuario": "30712345671", "clave": "x"})
    assert api.post(url, json={"sitios": ["xubio", "arba"]}).status_code == 200
    for _ in range(100):
        estado = api.get("/api/descarga").json()
        if not estado["activa"]:
            break
        time.sleep(0.05)
    assert [s["estado"] for s in estado["sitios"]] == ["ok", "error"]
    assert "clave-secreta" not in json.dumps(estado)
    assert api.get(f"/api/liquidaciones/{liq['id']}").json()["resultado"]["ventas"]["neto"] == 1000
