# Offline demo: the safe fallback when the internet or Supabase fails. No database, no Gemini, no live weather.
# These variables are set for this process only and win over .env (python-dotenv never overrides the environment).
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\start-demo.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

$env:ITINERARY_STORE = "memory"
$env:WEATHER_MODE = "mock"
$env:RECOMMENDER_MODE = "canned"
$env:RECOMMENDER_FALLBACK = "canned"

Write-Host "Demo mode: memory store, mock weather, canned recommender. http://0.0.0.0:8000"
& $py -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
