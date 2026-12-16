# Liquidación IVA e IIBB (FO 04-03)

Página web que arma la hoja «Liq» del papel de trabajo FO 04-03: Ingresos Brutos por jurisdicción,
IVA, asientos y controles. Angular (página), Python con FastAPI (cálculo) y Playwright (bots).

## Abrir

```powershell
.\iniciar.ps1
```

Abre http://localhost:4230. La primera vez instala las dependencias. Necesita Python, Node y Google Chrome.

## Uso

1. **Clientes**: nombre (igual que en Xubio), CUIT, coeficientes, alícuotas y claves. También se puede
   importar el `config.json` de la app de escritorio.
2. **Liquidaciones**: crear el mes, o soltar un FO 04-03 ya armado.
3. **Archivos**: bajar con los bots o soltar las descargas. El tipo de archivo se reconoce por el contenido.
4. Revisar **Controles**, completar saldos anteriores si faltan y **Descargar Excel** (sale con fórmulas).

### Archivos que hacen falta

| Archivo | De dónde sale | Para qué |
|---|---|---|
| Libro IVA Ventas | Xubio, Impuestos | **Obligatorio.** Base de IIBB y débito fiscal |
| Libro IVA Compras | Xubio, Impuestos | **Obligatorio.** Crédito fiscal |
| Retenciones y percepciones | AGIP, Gestión-AR (Excel) | Créditos de IIBB en CABA |
| Deducciones | ARBA, «Descarga para Importar» (ZIP) | Créditos de IIBB en Buenos Aires |
| Mis Retenciones, impuestos 767 y 216 | ARCA (Excel) | Créditos de IVA |
| SIRCREB | SIFERE Web (PDF) | Recaudaciones bancarias por jurisdicción |
| SIRTAC | SIFERE Web (Excel o PDF) | Recaudaciones de tarjetas por jurisdicción |
| Informe de retenciones y percepciones | Xubio, Impuestos | Opcional: control contra los organismos |

Se puede soltar la carpeta que arma la app de escritorio: lo que no hace falta o está repetido se saltea.
Los coeficientes, las alícuotas, el vencimiento y los saldos del primer mes se cargan a mano.

Al crear un mes, los saldos a favor se toman del mes anterior si está cargado.

## Dónde queda todo

- Liquidaciones y clientes: `backend/datos/` (fuera de git).
- Claves: Administrador de credenciales de Windows. Nunca van a un archivo ni vuelven a la página.

## Código

- `backend/app/calculo.py`: todas las cuentas, sin archivos ni red.
- `backend/app/lectores.py`: reconoce y lee cada archivo.
- `backend/app/excel.py`: arma el Excel de salida.
- `backend/app/bots/`: descargas de Xubio, AGIP, ARBA y ARCA. Solo descargan, no presentan ni pagan.
- `frontend/src/app/`: las tres pantallas.

Pruebas:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m pytest -q
```
