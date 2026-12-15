# Run from a regular Windows PowerShell window. One application process per database.
param([switch]$EnableScheduler, [switch]$RefreshDependencies, [switch]$CheckOnly)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)

function Assert-CareerCommand([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit $LASTEXITCODE)" }
}

if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    py -3.12 -m venv .venv
    Assert-CareerCommand "Create virtual environment"
    $RefreshDependencies = $true
}
$python = (Resolve-Path -LiteralPath ".venv\Scripts\python.exe").Path
if ($RefreshDependencies -or -not (Test-Path -LiteralPath ".venv\Scripts\alembic.exe") -or
    -not (Test-Path -LiteralPath ".venv\careeros-pyproject.sha256") -or
    (Get-Content -LiteralPath ".venv\careeros-pyproject.sha256" -Raw).Trim() -ne (Get-FileHash -LiteralPath "pyproject.toml").Hash) {
    & $python -m pip install -e ".[dev,browser]"
    Assert-CareerCommand "Install Python dependencies"
    Set-Content -LiteralPath ".venv\careeros-pyproject.sha256" -Value (Get-FileHash -LiteralPath "pyproject.toml").Hash
}
& $python -m pip check
Assert-CareerCommand "Check Python dependencies"
Push-Location -LiteralPath frontend
try {
    if ($RefreshDependencies -or -not (Test-Path -LiteralPath "node_modules\.package-lock.json") -or
        (Get-Item -LiteralPath "package-lock.json").LastWriteTimeUtc -gt (Get-Item -LiteralPath "node_modules\.package-lock.json").LastWriteTimeUtc) {
        npm.cmd ci --ignore-scripts --no-audit --no-fund
        Assert-CareerCommand "Install locked frontend dependencies"
    }
    npm.cmd run build
    Assert-CareerCommand "Build dashboard"
} finally { Pop-Location }
& $python -m alembic upgrade head
Assert-CareerCommand "Migrate database"
if ($EnableScheduler) { $env:CAREEROS_SCHEDULER_ENABLED = "true" }
if ($CheckOnly) {
    & $python -c "from careeros.main import app; print(app.title, 'configuration valid')"
    Assert-CareerCommand "Validate configuration"
    return
}
Write-Host "CareerOS AI is starting at http://127.0.0.1:8000 (Ctrl+C stops it)"
& $python -m uvicorn careeros.main:app --host 127.0.0.1 --port 8000
Assert-CareerCommand "Run CareerOS"
