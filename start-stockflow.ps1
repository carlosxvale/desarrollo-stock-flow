$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $projectRoot

$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "No existe el entorno virtual .venv. Ejecute primero: uv sync"
}

foreach ($port in @(8001, 8501)) {
    Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
        ForEach-Object {
            if ($_.OwningProcess -and $_.OwningProcess -ne 0) {
                Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
            }
        }
}

& $python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) {
    throw "No se pudieron aplicar las migraciones."
}

$api = Start-Process -FilePath $python -ArgumentList @(
    "-m", "uvicorn", "stockflow.main:app",
    "--app-dir", "backend",
    "--host", "127.0.0.1",
    "--port", "8001"
) -PassThru -WindowStyle Hidden

$apiReady = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:8001/health" -TimeoutSec 2
        if ($response.status -eq "ok") {
            $apiReady = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
if (-not $apiReady) {
    if ($api -and -not $api.HasExited) {
        Stop-Process -Id $api.Id -Force
    }
    throw "La API no pudo iniciarse."
}

$streamlit = Start-Process -FilePath $python -ArgumentList @(
    "-m", "streamlit", "run", "frontend/app.py",
    "--server.address", "127.0.0.1",
    "--server.headless", "true",
    "--browser.gatherUsageStats", "false"
) -PassThru -WindowStyle Hidden

$streamlitReady = $false
for ($attempt = 0; $attempt -lt 30; $attempt++) {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8501" -TimeoutSec 2 -UseBasicParsing
        if ($response.StatusCode -eq 200) {
            $streamlitReady = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}
if (-not $streamlitReady) {
    if ($streamlit -and -not $streamlit.HasExited) {
        Stop-Process -Id $streamlit.Id -Force
    }
    throw "La interfaz no pudo iniciarse."
}

Start-Process "http://127.0.0.1:8501"
Write-Host "StockFlow esta listo: http://127.0.0.1:8501"
