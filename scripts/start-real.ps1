# Real use (phones, exhibition): settings come from .env (see the "Real use" block in .env.example).
# Applies the orbis_* schema first when ITINERARY_STORE=postgres and DATABASE_URL is set (idempotent, never drops),
# then serves the API (and the built front ends) on all interfaces, port 8000.
# Usage (repo root or anywhere):  powershell -ExecutionPolicy Bypass -File scripts\start-real.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

# Ask Python (which loads .env the same way the server does) whether Postgres is configured. The URL is never printed.
$usePostgres = & $py -c "import os, backend.app.config; print('yes' if (os.getenv('ITINERARY_STORE') or '').strip().lower() == 'postgres' and (os.getenv('DATABASE_URL') or '').strip() else 'no')"
if ($LASTEXITCODE -ne 0) { throw "Could not read the settings (python failed)." }

if ($usePostgres -eq "yes") {
    Write-Host "ITINERARY_STORE=postgres: applying the orbis_* schema"
    & $py scripts/apply_orbis_schema.py
    if ($LASTEXITCODE -ne 0) { throw "Schema step failed; fix DATABASE_URL or use scripts\start-demo.ps1." }
} else {
    Write-Host "Postgres not configured (ITINERARY_STORE/DATABASE_URL): itineraries stay in memory."
}

Write-Host "Starting Orbis on http://0.0.0.0:8000  (check /api/health for itinerary_store)"
& $py -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
