# CareerOS AI — Windows PowerShell Single-Command Launcher
param(
    [switch]$EnableScheduler
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating Python 3.12 virtual environment..."
    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
}

if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Host "Building frontend UI..."
    Push-Location frontend
    npm install --no-audit --no-fund
    npm run build
    Pop-Location
}

Write-Host "Running Alembic database migrations..."
.\.venv\Scripts\alembic.exe upgrade head

if ($EnableScheduler) {
    $env:CAREEROS_SCHEDULER_ENABLED = "true"
}

Write-Host "Starting CareerOS AI at http://127.0.0.1:8000 (Press Ctrl+C to stop)..."
.\.venv\Scripts\uvicorn.exe careeros.main:app --host 127.0.0.1 --port 8000
