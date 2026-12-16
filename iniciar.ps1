# Levanta Liquidacion en esta PC: backend (8020) y pagina (4230). Ctrl+C cierra todo.
# Sin acentos a proposito: Windows PowerShell 5.1 los lee mal en archivos UTF-8 sin BOM.
param([switch]$SinNavegador)
$ErrorActionPreference = 'Stop'
$raiz = $PSScriptRoot
$python = Join-Path $raiz '.venv\Scripts\python.exe'
$requisitos = Join-Path $raiz 'backend\requirements.txt'
$frontend = Join-Path $raiz 'frontend'

function Paso($texto) { Write-Host "==> $texto" -ForegroundColor Cyan }

foreach ($puerto in 8020, 4230) {
    if (Get-NetTCPConnection -LocalPort $puerto -State Listen -ErrorAction SilentlyContinue) {
        throw "El puerto $puerto ya esta en uso. Liquidacion ya esta abierto? Cerralo y proba de nuevo."
    }
}

if (-not (Test-Path $python)) {
    Paso 'Creando el entorno de Python'
    python -m venv (Join-Path $raiz '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear .venv. Esta instalado Python?' }
}

# Solo instala si cambio la lista de dependencias.
$marca = Join-Path $raiz '.venv\requisitos.sha256'
$huella = (Get-FileHash $requisitos).Hash
if (-not (Test-Path $marca) -or (Get-Content $marca) -ne $huella) {
    Paso 'Instalando dependencias de Python'
    & $python -m pip install -q --disable-pip-version-check -r $requisitos
    if ($LASTEXITCODE -ne 0) { throw 'Fallo la instalacion de Python.' }
    Set-Content $marca $huella
}
if (-not (Test-Path (Join-Path $frontend 'node_modules'))) {
    Paso 'Instalando dependencias de Angular (la primera vez tarda)'
    npm --prefix $frontend ci --no-fund --no-audit
    if ($LASTEXITCODE -ne 0) { throw 'Fallo npm ci. Esta instalado Node?' }
}

Paso 'Iniciando el backend'
$backend = Start-Process $python -NoNewWindow -PassThru -WorkingDirectory (Join-Path $raiz 'backend') `
    -ArgumentList '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8020'
try {
    Paso 'Iniciando la pagina en http://localhost:4230 (Ctrl+C para cerrar)'
    if ($SinNavegador) { npm --prefix $frontend start } else { npm --prefix $frontend start -- --open }
}
finally {
    if (-not $backend.HasExited) { taskkill /PID $backend.Id /T /F | Out-Null }
}
