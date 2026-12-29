# Liquidación IVA e IIBB (FO 04-03)

Página web que arma la hoja «Liq» del papel de trabajo FO 04-03: Ingresos Brutos por jurisdicción,
IVA, asientos y controles. Angular (página), Python con FastAPI (cálculo) y Playwright (bots).

## Abrir

```powershell
.\iniciar.ps1
```

Abre http://localhost:4200. La primera vez instala las dependencias. Necesita Python, Node y Google Chrome.

## Uso

1. **Clientes**: nombre (igual que en Xubio), CUIT, coeficientes, alícuotas y claves. Se cargan a mano, con un
   Excel (hay un modelo para bajar) o pegando un texto. Antes de guardar muestra qué es nuevo y qué cambia.
2. **Liquidaciones**: elegir un cliente y un mes, y seguir con el botón, o soltar un FO 04-03 ya armado. Al medio
   está el historial. Rojo: falta un archivo o hay un error. Amarillo: hay algo para revisar. Verde: todo bien.
   Cada mes se hace en cuatro pasos:
   1. **Archivos**: cargarlos a mano (se reconoce solo qué es cada uno) o pedirle a un bot que los baje.
      **Vista previa** muestra el archivo y lo que se tomó de él.
   2. **Revisión**: lo que hay que corregir, con el motivo y cómo se arregla, y el informe de Xubio comparado con
      lo que informan AGIP, ARBA y ARCA.
   3. **Cálculo**: Ingresos Brutos, IVA, asientos y saldos anteriores de IVA.
   4. **Excel**: el FO 04-03 (Ventas, Compras, Liq, Per IIBB, Ret IIBB, Sircreb y Ret y Per AFIP) y el borrador en
      pantalla, y los dos para bajar con fórmulas. En las hojas de percepciones y retenciones, la columna «Control»
      dice si cada renglón está en Xubio y en el organismo. «Comparar con mi
      Excel» pone la hoja de la página al lado de la de un FO 04-03 ya hecho, recuadro por recuadro, y explica
      qué cambia y por qué.

Hasta que no estén los archivos obligatorios, los pasos 2 a 4 quedan bloqueados y no se puede bajar el
Excel. Si de algo no hubo movimientos, se marca «No hubo en el mes».

### Proyección de IVA

En **Proyecciones**: se elige el cliente y el mes, y ahí mismo queda el historial. Dice cuánto IVA va a pagar el cliente con lo
registrado hasta un día del mes, como mucho hoy. No toca la liquidación. El bot entra a Xubio y a ARCA: toma el saldo de IVA de la declaración presentada (Portal IVA) y le resta lo compensado (Cuentas Tributarias). Es el único que trabaja con Chrome a la vista; los demás van ocultos.

### Si un bot falla

Lo que llegó a bajar queda cargado. En **Archivos** dice en qué paso frenó, muestra la pantalla del sitio
y deja reintentar solo ese. También explica cómo bajarlo a mano. Un archivo de otro mes o de otro CUIT no
se carga, y una descarga fallida no pisa lo que ya estaba bien.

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
| SIRCAR | SIFERE Web (Excel, uno por provincia) | Retenciones y percepciones de las demás provincias |
| Ventas por Provincia | Xubio (Excel) | La base de una jurisdicción nueva, que todavía no tiene coeficiente |
| Informe de retenciones y percepciones | Xubio, Impuestos | Opcional: control contra los organismos |

Se puede soltar la carpeta que arma la app de escritorio: lo que no hace falta o está repetido se saltea.
Los coeficientes, las alícuotas y los saldos del primer mes se cargan a mano.

Al crear un mes, los saldos a favor se toman del mes anterior si está cargado.

El saldo a favor anterior de IIBB sale de la declaración del mes previo: SIFERE Web, SIFERE, Resumen de DDJJs y
Pagos. Lo trae el bot de ARCA, junto con los archivos; «Traer solo esto», en Archivos, no baja nada más. Si el mes ya
figura presentado, avisa cuando el resultado no es el mismo. En la proyección, los saldos anteriores de IVA salen de Xubio;
en la liquidación se cargan a mano si no está el mes anterior.

## App de escritorio

```powershell
.\build_app.ps1 -CopiarDatos
```

Arma `dist\LiquidacionIVA\LiquidacionIVA.exe` y, con Inno Setup 6, el instalador `dist\LiquidacionIVA-Setup.exe` para
otra PC. La app guarda sus datos aparte, en `Documentos\LiquidacionIVA`. `-CopiarDatos` le pasa los clientes y
liquidaciones de acá, si todavía no tiene. La otra PC necesita Google Chrome para los bots, y ahí hay que cargar las claves.

### Publicar una versión

1. Subir el número de `VERSION` (por ejemplo, de 1.0.0 a 1.0.1) y correr `.\build_app.ps1`.
2. En GitHub, crear un release con el tag `v` más ese número (`v1.0.1`) y adjuntar `dist\LiquidacionIVA-Setup.exe`,
   sin cambiarle el nombre.

Las apps instaladas lo encuentran al abrirse: lo bajan, comprueban que sea el publicado y lo instalan al cerrarse.
Con «Actualizar ahora», en el encabezado, se instala en el momento. Los datos no se tocan.

Para instalarla por primera vez en una PC:

```powershell
$f = "$env:TEMP\LiquidacionIVA-Setup.exe"; curl.exe -fL -o $f https://github.com/OscarFlores18/Liquidacion/releases/latest/download/LiquidacionIVA-Setup.exe; if ($?) { Start-Process $f }
```

## Dónde queda todo

- Liquidaciones, clientes y copia de los archivos cargados: `backend/datos/` (fuera de git).
- Claves: Administrador de credenciales de Windows. Nunca van a un archivo ni vuelven a la página.

## Código

- `backend/app/calculo.py`: todas las cuentas, sin archivos ni red.
- `backend/app/lectores.py`: reconoce y lee cada archivo.
- `backend/app/borrador.py`: el borrador del papel de trabajo, para la pantalla y para Excel.
- `backend/app/vistas.py`: la vista previa de los archivos.
- `backend/app/hoja_liq.py`: la hoja «Liq», en las mismas celdas que la planilla del estudio.
- `backend/app/excel.py`: arma el FO 04-03 completo.
- `backend/app/comparar.py`: la comparación con un FO 04-03 ya hecho.
- `backend/app/actualizacion.py`: busca, baja e instala la versión nueva de la app.
- `backend/app/bots/`: descargas de Xubio, AGIP, ARBA y ARCA. Solo descargan, no presentan ni pagan.
- `frontend/src/app/`: las tres pantallas.

Pruebas:

```powershell
cd backend; ..\.venv\Scripts\python.exe -m pytest -q
```
