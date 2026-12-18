<#
.SYNOPSIS
  Arma Liquidación IVA e IIBB como app de Windows: dist\LiquidacionIVA\LiquidacionIVA.exe
  y, si está Inno Setup 6, el instalador dist\LiquidacionIVA-Setup.exe.

.DESCRIPTION
  1. Compila la página (Angular).
  2. Instala pywebview y PyInstaller en .venv.
  3. Empaqueta desktop.py con el backend y la página adentro.
  4. Arma el instalador: un solo archivo para llevar a otra PC.

  Los datos de la app quedan en Documentos\LiquidacionIVA. Los bots usan el Google Chrome de la PC.

.PARAMETER CopiarDatos
  Copia tus clientes y liquidaciones (backend\datos) a la app, solo si allá todavía no hay nada.
  Las claves no se copian: están en el Administrador de credenciales de Windows y en esta PC ya las ve.

.EXAMPLE
  .\build_app.ps1
  .\build_app.ps1 -CopiarDatos
#>
param([switch]$CopiarDatos)

$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
Set-Location $raiz
$nombre = 'LiquidacionIVA'

function Paso($texto) { Write-Host "`n==> $texto" -ForegroundColor Cyan }

# En PowerShell 5.1, con 'Stop', lo que un programa escribe en stderr corta el script aunque
# termine bien. Se mira $LASTEXITCODE después de cada llamada.
function Externo([scriptblock]$Comando, [string]$Falla) {
    $ErrorActionPreference = 'Continue'
    & $Comando
    if ($LASTEXITCODE -ne 0) { throw $Falla }
}

# Con la app abierta Windows no deja reemplazar sus archivos.
$dist = Join-Path $raiz 'dist'
if (Get-Process $nombre -ErrorAction SilentlyContinue | Where-Object { -not $_.Path -or $_.Path.StartsWith($dist, 'OrdinalIgnoreCase') }) {
    throw 'La app está abierta: cerrala y volvé a correr este script.'
}

$python = Join-Path $raiz '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    Paso 'Creando el entorno de Python'
    Externo { py -3 -m venv .venv } 'No se pudo crear .venv. ¿Está instalado Python?'
}
$version = (Get-Content (Join-Path $raiz 'VERSION') -Raw).Trim()
Write-Host "Versión $version"

Paso '1/4 Compilando la página'
Push-Location (Join-Path $raiz 'frontend')
try {
    if (-not (Test-Path 'node_modules')) { Externo { npm ci --no-fund --no-audit } 'npm ci falló. ¿Está instalado Node?' }
    Externo { npx ng build } 'ng build falló.'
} finally { Pop-Location }
$web = Join-Path $raiz 'frontend\dist\liquidacion\browser'
if (-not (Test-Path (Join-Path $web 'index.html'))) { throw "No quedó la página compilada en $web" }

Paso '2/4 Verificando pywebview y PyInstaller'
Externo { & $python -m pip install --disable-pip-version-check -q -r (Join-Path $raiz 'backend\requirements-desktop.txt') } 'pip install falló.'

Paso '3/4 Empaquetando'
$env:PYTHONPATH = Join-Path $raiz 'backend'
$argumentos = @(
    '-m', 'PyInstaller', 'desktop.py', '--noconfirm', '--clean', '--onedir', '--noconsole', '--name', $nombre,
    '--specpath', (Join-Path $raiz 'build'),
    '--icon', (Join-Path $raiz 'assets\icono.ico'),
    '--paths', (Join-Path $raiz 'backend'),
    '--add-data', "$web;web",
    '--add-data', "$(Join-Path $raiz 'VERSION');.",
    # El logo que va en los papeles: se lee al lado de borrador.py.
    '--add-data', "$(Join-Path $raiz 'backend\app\recursos');app\recursos",
    '--collect-submodules', 'app', '--collect-submodules', 'uvicorn', '--collect-submodules', 'keyring.backends',
    # La lectura de los PDF de SIRCREB trae su propia DLL.
    '--collect-all', 'pypdfium2', '--collect-all', 'pypdfium2_raw',
    '--hidden-import', 'xlrd',
    '--exclude-module', 'pytest', '--exclude-module', 'PIL._avif'
)
Externo { & $python @argumentos } 'PyInstaller falló.'
$exe = Join-Path $dist "$nombre\$nombre.exe"
$interno = Join-Path $dist "$nombre\_internal"
foreach ($falta in $exe, "$interno\web\index.html", "$interno\app\recursos\logo.jpeg", "$interno\playwright\driver\node.exe") {
    if (-not (Test-Path $falta)) { throw "Falta en la app: $falta" }
}

# Los datos del programa nunca van adentro de la app: el instalador se lleva a otras PC.
if (Get-ChildItem $interno -Recurse -File -Include 'clientes.json', 'config*.json' | Where-Object { $_.FullName -notlike '*\playwright\*' }) {
    throw 'Quedaron datos de clientes adentro de la app: no la repartas.'
}

$destino = Join-Path $HOME "Documents\$nombre\datos"
if ($CopiarDatos) {
    $origen = Join-Path $raiz 'backend\datos'
    if (Test-Path (Join-Path $destino 'clientes.json')) {
        Write-Host "Ya hay datos en ${destino}: no se copian, para no pisarlos." -ForegroundColor Yellow
    } elseif (Test-Path $origen) {
        New-Item -ItemType Directory -Force $destino | Out-Null
        Copy-Item (Join-Path $origen '*') $destino -Recurse -Force
        Write-Host "Datos copiados a $destino" -ForegroundColor Green
    }
}

$iscc = @(${env:ProgramFiles(x86)}, $env:ProgramFiles, (Join-Path $env:LOCALAPPDATA 'Programs')) |
    Where-Object { $_ } | ForEach-Object { Join-Path $_ 'Inno Setup 6\ISCC.exe' } | Where-Object { Test-Path $_ } | Select-Object -First 1
$setup = Join-Path $dist "$nombre-Setup.exe"
# Uno viejo no puede pasar por el de esta versión.
if (Test-Path $setup) { Remove-Item $setup -Force }
if ($iscc) {
    Paso '4/4 Armando el instalador'
    Externo { & $iscc /Q "/DVersion=$version" (Join-Path $raiz "installer\$nombre.iss") } 'Inno Setup falló.'
} else {
    Write-Host "`nSin Inno Setup 6 (gratis, jrsoftware.org): no se arma el instalador." -ForegroundColor Yellow
}

Write-Host "`nListo: $exe" -ForegroundColor Green
if (Test-Path $setup) { Write-Host "Instalador para otra PC: $setup" -ForegroundColor Green }
Write-Host "Los datos de la app quedan en $destino"
