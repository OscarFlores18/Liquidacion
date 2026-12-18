import io
import json
import time
import zipfile
from decimal import Decimal

import openpyxl
import pytest
from fastapi.testclient import TestClient

from app import almacen, borrador, calculo, descargas, excel
from app.bots.xubio import parecido
from app.lectores import ArchivoInvalido, Lectura, NoHaceFalta, _leer_sircreb, _leer_sirtac_pdf, fecha, leer, numero
from app.main import app
from conftest import a_bytes, fila_libro, libro_iva, papel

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
    assert lectura.clases == {"arba_per", "arba_ret", "arba_banc", "arba_tarj"}  # lo que no trae es porque no hubo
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
    assert h["B14"].value == 0.6 and h["O14"].value == 500 and h["C14"].value.startswith("=ROUND(B8*B14")


def test_datos_invalidos_y_origen_ajeno():
    r = api.post("/api/clientes", json={"nombre": "X", "cuit": "30712345672"})
    assert r.status_code == 400 and "CUIT no es válido" in r.json()["detail"]
    assert api.get("/api/liquidaciones/..%2Fclientes").status_code == 404
    assert api.get("/api/liquidaciones", headers={"Origin": "https://otra.com"}).status_code == 403


def traer(texto="", guardar=False, archivo=None):
    r = api.post("/api/clientes/importar", data={"texto": texto, "guardar": str(guardar).lower()},
                 files={"archivo": archivo} if archivo else None)
    assert r.status_code == 200, r.text
    return r.json()


def coeficientes(c):
    return {j["codigo"]: (j["coeficiente"], j["alicuota"]) for j in c["jurisdicciones"]}


def test_importar_config_y_no_devolver_claves(aislado):
    config = {"clientes": {"PRUEBA SRL": {"agip": {"cuit_login": "20123456786", "clave": "secreta-1", "cuit_representado": "30712345671"},
                                          "arba": {"cuit": "30712345671", "clave": "secreta-2"}}, "ROTO": {}}}
    r = traer(archivo=("config.json", json.dumps(config)), guardar=True)
    assert [(c["nombre"], c["estado"], c["error"]) for c in r["clientes"]] == [("PRUEBA SRL", "nuevo", None), ("ROTO", "error", "Falta el CUIT.")]
    texto = api.get("/api/clientes").text
    assert "secreta" not in texto + json.dumps(r) and "secreta-1" in aislado.values()
    claves = json.loads(texto)["clientes"][0]["claves"]
    assert claves["agip"]["cargada"] and claves["arba"]["cargada"] and not claves["arca"]["cargada"]


def test_clientes_desde_el_excel_modelo(aislado):
    wb = openpyxl.load_workbook(io.BytesIO(api.get("/api/clientes/modelo").content))
    h = wb["Clientes"]
    titulos = [c.value for c in h[1]]
    datos = {"Nombre": "UNO SRL", "CUIT": 30712345671, "Categoría": "Monotributista", "CABA coeficiente": 0.6, "CABA alícuota %": 3,
             "Buenos Aires coeficiente": 0.4, "Buenos Aires alícuota %": 0.015, "AGIP usuario": "20-12345678-6", "AGIP clave": "secreta", "ARBA clave": "otra"}
    for titulo, valor in datos.items():
        h.cell(2, titulos.index(titulo) + 1).value = valor
    h.cell(2, titulos.index("Buenos Aires alícuota %") + 1).number_format = "0.00%"
    archivo = ("clientes.xlsx", a_bytes(wb))
    c = traer(archivo=archivo)["clientes"][0]
    assert (c["cuit"], c["categoria"], c["estado"], c["claves"]) == ("30712345671", "mono", "nuevo", ["agip"])
    assert coeficientes(c) == {901: (0.6, 3), 902: (0.4, 1.5)}
    assert c["avisos"] == ["La clave de ARBA no se guarda: falta el usuario."]
    assert api.get("/api/clientes").json()["clientes"] == [] and not aislado  # Mirar no guarda nada.
    traer(archivo=archivo, guardar=True)
    assert "secreta" in aislado.values()
    # El modelo que se baja después trae lo cargado: subirlo igual no cambia nada.
    assert [c["estado"] for c in traer(archivo=("m.xlsx", api.get("/api/clientes/modelo").content))["clientes"]] == ["igual"]


@pytest.mark.parametrize("texto", [
    "UNO SRL, CUIT 30-71234567-1, CABA 0,6 al 3%, Buenos Aires 0,4 al 1,5%",
    "30712345671 UNO SRL; Responsable Inscripto; 901 CABA: 60% 3%; 902 Buenos Aires: 40% 1,5%",
    "Cliente: UNO SRL\nCUIT: 30-71234567-1\nCABA: coeficiente 0.6, alícuota 3\nPcia. de Buenos Aires: alícuota 1.5 coeficiente 0.4",
    "UNO SRL\n30-71234567-1\nCoeficiente CABA: 0,6\nAlícuota CABA: 3\nCoeficiente Buenos Aires: 0,4\nAlícuota Buenos Aires: 1,5%",
    "Razón Social\tCUIT\tCoef. CABA\tAlíc. CABA\tCoef. Bs. As.\tAlíc. Bs. As.\nUNO SRL\t30-71234567-1\t0,6\t3\t0,4\t1,5",
    "Cliente;CUIT;Jurisdicción;Coeficiente;Alícuota\nUNO SRL;30712345671;901;0,6;3\n;;Buenos Aires;0,4;1,5",
])
def test_clientes_desde_texto(texto):
    r = traer(texto)
    assert len(r["clientes"]) == 1 and r["avisos"] == []
    c = r["clientes"][0]
    assert (c["nombre"], c["cuit"], c["avisos"], c["error"]) == ("UNO SRL", "30712345671", [], None)
    assert coeficientes(c) == {901: (0.6, 3), 902: (0.4, 1.5)}


def test_texto_con_varios_clientes_y_claves(aislado):
    texto = """UNO SRL - 30-71234567-1 - CABA 1 3%
AGIP: 20-12345678-6 / cla;ve: 1
Clave ARCA: perdida

DOS DE CORDOBA SA 30-50000001-5 Córdoba 0,7 3,5 Santa Fe 0,2 3
esto no es nada"""
    r = traer(texto, guardar=True)
    uno, dos = r["clientes"]
    assert coeficientes(uno) == {901: (1, 3)} and uno["claves"] == ["agip"]
    assert "cla;ve: 1" in aislado.values() and "perdida" not in aislado.values() and "cla;ve" not in json.dumps(r)
    assert dos["nombre"] == "DOS DE CORDOBA SA" and coeficientes(dos) == {904: (0.7, 3.5), 921: (0.2, 3)}
    assert dos["avisos"] == ["Los coeficientes suman 0,9 y tienen que sumar 1."]
    assert r["avisos"] == ["Renglón 6: no se entendió «esto no es nada»."]
    # Lo que el texto no trae queda como estaba.
    r = traer("30-71234567-1\nAlícuota CABA: 4", guardar=True)["clientes"][0]
    assert (r["nombre"], r["estado"], r["cambios"]) == ("UNO SRL", "cambia", ["CABA, alícuota: 3 → 4"])
    assert traer("TRES SA 30-71234567-2")["clientes"][0]["error"].startswith("El CUIT no es válido")


def test_descarga_carga_lo_que_baja_el_bot(monkeypatch):
    liq = importar()
    libro = libro_iva("Cliente", [fila_libro("10/10/2026", "A-00001-00000002", 1000.0, 210.0)])

    def bajar(pedido):
        assert (pedido.desde, pedido.hasta, pedido.clave) == ("01/10/2026", "31/10/2026", "x")
        pedido.paso("Bajando")
        pedido.bajado("Xubio - IVA Ventas.xlsx", libro, "ventas")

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


def esperar_descarga():
    for _ in range(200):
        estado = api.get("/api/descarga").json()
        if not estado["activa"]:
            return estado
        time.sleep(0.05)
    raise AssertionError("no terminó")


def test_si_el_bot_falla_a_mitad_se_carga_lo_que_bajo(monkeypatch):
    liq = importar()
    url = f"/api/liquidaciones/{liq['id']}"
    api.delete(f"{url}/archivos/arca")
    api.delete(f"{url}/archivos/agip_per")

    def arca(pedido):
        pedido.paso("Consultando SIRE-IVA")
        pedido.sin_datos |= {"arca_sire", "arca", "ventas"}
        pedido.captura = b"foto"
        pedido.intentar("SIRCREB", None, lambda: 1 / 0)

    def agip(pedido):
        buena = "CUIT;Razon Social;Fecha Percepcion;N° Comprobante;Monto Percibido\n30500000015;UNO;07/10/2026;A1;45,50\n"
        pedido.bajado("AGIP - Percepciones.csv", buena.encode("latin-1"), "percepciones")
        pedido.bajado("AGIP - Retenciones.csv", b"<html>Sesion vencida</html>", "retenciones")

    monkeypatch.setattr(descargas.arca, "bajar", arca)
    monkeypatch.setattr(descargas.agip, "bajar", agip)
    for sitio in ("arca", "agip"):
        api.put(f"/api/clientes/{liq['cliente_id']}/claves/{sitio}", json={"usuario": "20", "clave": "x"})
    api.post(f"{url}/descargar", json={"sitios": ["arca", "agip"]})
    sitios = {s["clave"]: s for s in esperar_descarga()["sitios"]}
    assert sitios["arca"]["estado"] == "parcial" and sitios["arca"]["captura"]
    assert "SIRCREB" in sitios["arca"]["problemas"][0] and "Consultando SIRE-IVA" in sitios["arca"]["problemas"][0]
    assert api.get("/api/descarga/captura/arca").content == b"foto" and api.get("/api/descarga/captura/agip").status_code == 404
    assert sitios["agip"]["estado"] == "parcial" and "Retenciones.csv» vino mal" in sitios["agip"]["problemas"][0]
    cargados = {a["clase"]: a["cargado"] for a in api.get(url).json()["archivos"]}
    assert cargados["arca"]["cantidad"] == 0 and cargados["agip_per"]["cantidad"] == 1
    # «No hay ventas» no borra las que estaban.
    assert cargados["ventas"]["cantidad"] > 0 and any("ya había" in p for p in sitios["arca"]["problemas"])
    # Al reintentar uno, el otro conserva su resultado.
    api.post(f"{url}/descargar", json={"sitios": ["agip"]})
    assert {s["clave"]: s["estado"] for s in esperar_descarga()["sitios"]} == {"agip": "parcial", "arca": "parcial"}


def test_no_se_carga_un_archivo_de_otro_mes_ni_de_otro_cliente():
    liq = importar()
    url = f"/api/liquidaciones/{liq['id']}/archivos"
    libro = libro_iva("Cliente", [fila_libro(f"0{i}/08/2026", f"A-00001-0000000{i}", 10.0, 2.1) for i in range(1, 5)])
    r = api.post(url, files=[("archivos", ("IVA Ventas.xlsx", libro))])
    assert r.status_code == 400 and "es de otro mes: trae 08/2026" in r.json()["detail"]
    r = api.post(url, files=[("archivos", ("20111111112CP102026.TXT", TXT_ARBA))])
    assert r.status_code == 400 and "es del CUIT 20111111112" in r.json()["detail"]


def test_vista_previa_de_un_archivo():
    liq = importar()
    url = f"/api/liquidaciones/{liq['id']}"
    agip = "CUIT;Razon Social;Fecha Percepcion;N° Comprobante;Monto Percibido\n30500000015;UNO;07/10/2026;A1;1.045,50\n30500000015;DOS;30/09/2026;A2;4,50\n".encode("latin-1")
    api.post(f"{url}/archivos", files=[("archivos", ("AGIP - Per.csv", agip))])
    vista = api.get(f"{url}/archivos/agip_per/vista").json()
    assert vista["nombre"] == "AGIP - Per.csv" and vista["leido"]["totales"] == [1050] and vista["leido"]["otro_mes"] == [1]
    assert vista["original"][0]["filas"][1][1] == "UNO"
    bajado = api.get(f"{url}/archivos/agip_per/original")
    assert bajado.content == agip and bajado.headers["content-disposition"] == "attachment"
    assert api.get(f"{url}/archivos/sirtac/vista").status_code == 404
    # Al quitarlo no queda la copia en el disco.
    carpeta = almacen.DATOS / "originales" / liq["id"]
    assert any("AGIP" in a.name for a in carpeta.iterdir())
    api.delete(f"{url}/archivos/agip_per")
    assert not any("AGIP" in a.name for a in carpeta.iterdir())


def celdas_borrador(liq):
    hojas = borrador.vista(liq, calculo.calcular(liq))
    return {(h["nombre"], c["ref"]): c.get("v") for h in hojas for f in h["filas"] for c in f if "ref" in c}


@pytest.mark.parametrize("cambios", [
    {}, {"categoria": "mono"},
    {"iva": {"ajuste_cf": 3.5, "saldo_tecnico": 900, "saldo_libre": 40, "compensaciones": -15}},
    {"transporte": {"base": 250.55, "alicuota": 2}},
    {"jurisdicciones": [{"codigo": 901, "coeficiente": 0.3333, "alicuota": 3, "ajuste_base": 10, "saldo_anterior": 0},
                        {"codigo": 918, "coeficiente": 0.3333, "alicuota": 3, "ajuste_base": 0, "saldo_anterior": 5},
                        {"codigo": 923, "coeficiente": 0.3334, "alicuota": 1.5, "ajuste_base": 0, "saldo_anterior": 0}]},
])
def test_el_borrador_da_lo_mismo_que_el_calculo(cambios):
    """Las fórmulas del Excel, resueltas, contra el cálculo: son dos cuentas independientes."""
    liq = {**almacen.liquidacion(importar()["id"]), **cambios}
    extra = {**liq["comprobantes"]["ventas"][0], "tipo": "Nota Crédito", "numero": "A-1", "neto": {"21": -50, "5": 20}, "iva": {"21": -10.5, "5": 1}, "total": -39.5}
    liq["comprobantes"]["ventas"].append(extra)
    liq["comprobantes"]["compras"].append({**extra, "neto": {"2.5": 40}, "iva": {"2.5": 1}, "total": 41})
    r, celdas = calculo.calcular(liq), celdas_borrador(liq)
    hoja = {ref: v for (h, ref), v in celdas.items() if h == "Liquidación"}

    def al_lado(rotulo, col):
        fila = next(ref[1:] for ref, v in hoja.items() if v == rotulo)
        return hoja.get(f"{col}{fila}") or 0

    igual = lambda a, b: abs(float(a) - float(b)) < 0.005  # noqa: E731
    assert igual(hoja["B7"], r["base"])
    assert igual(al_lado("INGRESOS BRUTOS", "H"), r["iibb"]["total"]["impuesto"] + r["iibb"]["total"]["adicional"])
    assert igual(al_lado("IIBB A FAVOR", "H"), r["iibb"]["total"]["a_favor"])
    assert igual(al_lado("INGRESOS BRUTOS A PAGAR", "I"), r["iibb"]["total"]["a_pagar"])
    assert igual(al_lado("IVA DEBITO FISCAL", "H"), r["iva"]["debito"])
    assert igual(al_lado("IVA CREDITO FISCAL TOTAL", "I"), r["iva"]["credito"])
    assert igual(al_lado("IVA A PAGAR", "I"), r["iva"]["a_pagar"])
    assert igual(al_lado("IVA A FAVOR (NUEVO)", "H"), r["iva"]["saldo_tecnico"] + r["iva"]["saldo_libre"])
    for ref in [ref for ref, v in hoja.items() if v == "TOTALES"]:
        assert igual(hoja[f"H{ref[1:]}"], hoja[f"I{ref[1:]}"])


def test_excel_del_borrador():
    liq = importar()
    guardada = almacen.liquidacion(liq["id"])
    guardada["comprobantes"]["ventas"][0]["nombre"] = "=1+1"
    almacen.guardar_liquidacion(guardada)
    wb = openpyxl.load_workbook(io.BytesIO(api.get(f"/api/liquidaciones/{liq['id']}/borrador/excel").content))
    assert wb.sheetnames == ["Ventas", "Compras", "Liquidación"] and wb.active.title == "Liquidación"
    assert wb["Ventas"]["D6"].data_type == "s" and wb["Liquidación"]["B7"].value.startswith("=Ventas!")


def test_controles_de_lo_que_falta():
    liq = importar()
    url = f"/api/liquidaciones/{liq['id']}"
    r = api.delete(f"{url}/archivos/arca").json()["resultado"]
    assert "arca" in r["faltan"] and any("ARCA" in c["titulo"] and c["titulo"].startswith("Falta cargar") for c in r["controles"])
    r = api.put(f"{url}/archivos/arca/vacio").json()["resultado"]
    assert "arca" not in r["faltan"]


def test_sin_los_archivos_no_hay_excel():
    liq = importar()
    url = f"/api/liquidaciones/{liq['id']}"
    assert api.get("/api/liquidaciones").json()[0]["faltan"] == 0
    api.delete(f"{url}/archivos/compras")
    for ruta in ("borrador", "borrador/excel", "excel"):
        r = api.get(f"{url}/{ruta}")
        assert r.status_code == 400 and "Falta cargar: Libro IVA Compras" in r.json()["detail"]
    assert api.get(url).json()["resultado"]["faltan"] == ["compras"] and api.get("/api/liquidaciones").json()[0]["faltan"] == 1
    # Marcar «No hubo en el mes» también vale.
    api.put(f"{url}/archivos/compras/vacio")
    assert api.get(f"{url}/borrador/excel").status_code == 200


@pytest.mark.parametrize("cambios", [
    {}, {"categoria": "mono"}, {"vencimiento": "2026-11-13", "fecha_pago": "2026-11-23"},
    {"iva": {"ajuste_cf": 3.5, "saldo_tecnico": 900, "saldo_libre": 40, "compensaciones": 15}},
    {"iva": {"ajuste_cf": 0, "saldo_tecnico": 90000, "saldo_libre": 40, "compensaciones": 0}},
    {"transporte": {"base": 250.55, "alicuota": 2}},
    {"jurisdicciones": [{"codigo": 901, "coeficiente": 0.3333, "alicuota": 3, "ajuste_base": 10, "saldo_anterior": 0},
                        {"codigo": 918, "coeficiente": 0.3333, "alicuota": 3, "ajuste_base": 0, "saldo_anterior": 5},
                        {"codigo": 923, "coeficiente": 0.3334, "alicuota": 1.5, "ajuste_base": 0, "saldo_anterior": 0}]},
])
def test_la_hoja_liq_da_lo_mismo_que_el_calculo(cambios):
    liq = {**almacen.liquidacion(importar()["id"]), **cambios}
    r = calculo.calcular(liq)
    hoja = excel.vista(liq, r)[0]
    v = {c["ref"]: c["v"] for fila in hoja["filas"] for c in fila if c.get("ref")}

    def igual(ref, valor):
        assert abs(float(v[ref] or 0) - float(valor)) < 0.005, (ref, v[ref], valor)
    igual("B8", r["base"])
    igual("I40", r["iibb"]["total"]["impuesto"] + r["iibb"]["total"]["adicional"])
    igual("M40", r["iibb"]["total"]["a_pagar"])
    igual("N40", -r["iibb"]["total"]["a_favor"])
    igual("E47", r["iva"]["debito"])
    igual("E52", r["iva"]["credito"])
    igual("E63", r["iva"]["saldo_tecnico"] + r["iva"]["saldo_libre"] - r["iva"]["a_pagar"])
    if cambios.get("fecha_pago"):
        igual("T39", r["iibb"]["total"]["interes"])
    totales = [ref[1:] for ref, x in v.items() if ref[0] == "J" and x == "TOTAL"]
    assert len(totales) == 2
    for f in totales:
        igual(f"L{f}", v[f"M{f}"])
    if not cambios:
        # Los renglones quedan en las mismas celdas que en la planilla del estudio.
        assert {x: v[x] for x in ("I45", "I49", "I56", "H60", "I68", "B63")} == {
            "I45": "INGRESOS BRUTOS", "I49": "PERCEPCION DE IIBB PROV BS AS", "I56": "INGRESOS BRUTOS A PAGAR",
            "H60": "ASIENTO - DEVENGAMIENTO DE IVA", "I68": "IVA A PAGAR", "B63": "Total"}
        assert "A17" not in v and "A16" in v


def test_comparar_con_un_excel():
    id_ = importar()["id"]
    comparar = lambda: api.post(f"/api/liquidaciones/{id_}/comparar", files={"archivo": ("FO.xlsx", papel())}).json()  # noqa: E731
    r = comparar()
    assert r["causas"] == [] and all(x["igual"] for x in r["resultados"])
    liq = almacen.liquidacion(id_)
    liq["movimientos"].append({**next(m for m in liq["movimientos"] if m["clase"] == "agip_per"), "nombre": "NUEVO SA", "cuit": "30500000023", "importe": 70.0})
    liq["iva"]["saldo_libre"] = 50.21
    almacen.guardar_liquidacion(liq)
    r = comparar()
    per, saldo = r["causas"]
    assert (per["titulo"], per["pagina"], per["excel"]) == ("Percepciones de CABA", 115, 45)
    assert [m["nombre"] for m in per["solo_pagina"]] == ["NUEVO SA"] and per["solo_excel"] == []
    assert "le faltan 1" in per["motivo"] and "coincide con lo contabilizado en Xubio" in per["motivo"]
    assert saldo["manual"] and saldo["excel"] == 50 and r["manual"]["iva"]["saldo_libre"] == 50
    assert any("período 09/2026" in e for e in r["errores_excel"])
    otro = api.post(f"/api/liquidaciones/{id_}/comparar", files={"archivo": ("FO.xlsx", papel(cuit="30-50000001-5"))})
    assert otro.status_code == 400 and "otro CUIT" in otro.json()["detail"]


def test_los_avisos_dicen_que_hacer():
    r = calculo.calcular(liquidacion(vencimiento="2026-10-15", fecha_pago="2023-02-22", iva={"saldo_tecnico": 0.21}))
    avisos = {c["titulo"]: c for c in r["controles"] if c["nivel"] != "ok"}
    assert all(c["hacer"] for c in avisos.values())
    texto = " | ".join(avisos)
    for parte in ("centavos", "vencimiento (15/10/2026)", "fecha de pago (22/02/2023)"):
        assert parte in texto


def test_un_agente_en_varios_renglones_coincide():
    a, b, x = movimiento("agip_per", 901, 30), movimiento("agip_per", 901, 15), movimiento("xubio_retper", 901, 45, origen="xubio")
    cruce = calculo._cruce([a, b, x], 901, "percepcion", "Percepciones CABA (AGIP)")
    assert cruce["agentes"] == cruce["solo_xubio"] == cruce["solo_organismo"] == []
    cruce = calculo._cruce([a, x], 901, "percepcion", "Percepciones CABA (AGIP)")
    assert [(c["xubio"], c["organismo"]) for c in cruce["agentes"]] == [(45, 30)]


def test_los_saldos_salen_de_la_ddjj_anterior():
    from app.bots.arca import leer_ddjj
    ddjj = leer_ddjj([["202610", "$0,00", "$1.500,25", "$0,00", "$0,00"], ["202609", "$0,00", "$14.500,00", "$0,00", "$0,00"], ["202608", "$30,50", "$0,00", "$0,00", "$0,00"]])
    assert ddjj == {"202610": 1500.25, "202609": 14500, "202608": -30.5}
    liq = almacen.liquidacion(importar()["id"])
    hecho, dudas = almacen.aplicar_ddjj(liq, {901: ddjj, 902: {"202608": 9.0}})
    assert [j["saldo_anterior"] for j in liq["jurisdicciones"]] == [14500, 0]
    assert len(hecho) == 1 and "decía $ 500,00" in hecho[0] and len(dudas) == 1 and "09/2026 de 902" in dudas[0]
    avisos = [c["titulo"] for c in calculo.calcular(liq)["controles"] if c["nivel"] == "aviso"]
    assert any("CABA: este mes ya se presentó" in t for t in avisos) and not any("no es el que se declaró" in t for t in avisos)
    liq["jurisdicciones"][0]["saldo_anterior"] = 1
    assert any("saldo anterior de CABA no es el que se declaró" in c["titulo"] for c in calculo.calcular(liq)["controles"])
    # Si el mes anterior dio a pagar, no hay saldo a favor.
    almacen.aplicar_ddjj(liq, {901: {"202609": -80.0}})
    assert liq["jurisdicciones"][0]["saldo_anterior"] == 0


def test_el_bot_de_saldos_no_toca_los_archivos(monkeypatch):
    liq = importar()
    api.put(f"/api/clientes/{liq['cliente_id']}/claves/arca", json={"usuario": "20", "clave": "x"})

    def bajar(pedido):
        assert pedido.jurisdicciones == [901, 902]
        pedido.ddjj = {901: {"202609": 700.0}, 902: {"202609": 8.0}}
    monkeypatch.setattr(descargas.arca, "bajar_saldos", bajar)
    antes = almacen.liquidacion(liq["id"])["archivos"]
    descargas._un_sitio("sifere", almacen.liquidacion(liq["id"]), almacen.cliente(liq["cliente_id"]))
    despues = almacen.liquidacion(liq["id"])
    assert [j["saldo_anterior"] for j in despues["jurisdicciones"]] == [700, 8] and despues["archivos"] == antes


def test_los_importes_entran_en_su_columna():
    liq = almacen.liquidacion(importar()["id"])
    liq["comprobantes"]["ventas"][0]["neto"]["21"] = 1234567890.12
    for datos in (excel.generar(liq, calculo.calcular(liq)), borrador.excel(liq, calculo.calcular(liq))):
        for hoja in openpyxl.load_workbook(io.BytesIO(datos), data_only=True):
            unidas = {c.coord for c in hoja.merged_cells.ranges}
            for celda in (x for fila in hoja.iter_rows() for x in fila):
                if isinstance(celda.value, (int, float)) and "#,##0.00" in celda.number_format and celda.coordinate not in unidas:
                    # 10/11 por la letra más chica de la hoja Liq.
                    assert hoja.column_dimensions[celda.column_letter].width >= len(f"{celda.value:,.2f}") * 10 / 11, (hoja.title, celda.coordinate)


def test_el_excel_sale_con_los_resultados_escritos():
    liq = almacen.liquidacion(importar()["id"])
    r = calculo.calcular(liq)
    datos = excel.generar(liq, r)
    con, sin = (openpyxl.load_workbook(io.BytesIO(datos), data_only=d)["Liq 102026"] for d in (True, False))
    assert abs(con["N14"].value + float(r["iibb"]["filas"][0]["a_favor"])) < 0.005 and sin["N14"].value.startswith("=MIN")
    assert con["F63"].value in ("Saldo a favor", "Saldo a pagar", "Sin saldo")
    # Las celdas unidas llevan borde solo por afuera.
    assert not (sin["D2"].border.left and sin["D2"].border.left.style)


def test_armar_solo_con_un_excel():
    subir = lambda datos, donde="": api.post(f"/api/prueba{donde}", files={"archivo": ("FO.xlsx", datos)})  # noqa: E731
    r = subir(papel()).json()
    assert r["prueba"] | {"archivo_ok": True, "ventas": 1, "compras": 1, "periodo": "2026-10"} == r["prueba"]
    assert [len(f) for f in r["hojas"]["pagina"]["filas"]] == [len(f) for f in r["hojas"]["excel"]["filas"]]
    assert r["hojas"]["pagina"]["anchos"] == r["hojas"]["excel"]["anchos"]
    e60 = next(d for d in r["hojas"]["diferencias"] if d["ref"] == "E60")
    assert e60["excel"] == -9999 and e60["titulo"] == "Saldo final · I párrafo"
    assert api.get("/api/liquidaciones").json() == [] and api.get("/api/clientes").json()["clientes"] == []
    # El archivo que arma la página, vuelto a cargar, da igual en todos los recuadros.
    armado = subir(papel(), "/excel")
    vuelta = subir(armado.content).json()
    assert vuelta["hojas"]["diferencias"] == [] and vuelta["hojas"]["iguales"] > 200 and vuelta["prueba"]["archivo_ok"]
    assert subir(b"hola").status_code == 400
