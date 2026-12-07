# Build both front ends so the backend can serve them: the traveller app at / and the operator console at /console/.
# Installs packages first when node_modules is missing. Then start the backend (scripts\start-demo.ps1 or
# scripts\start-real.ps1) and open http://localhost:8000/.
# Usage:  powershell -ExecutionPolicy Bypass -File scripts\build-all.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

foreach ($name in @("dashboard", "app")) {
  $dir = Join-Path $root $name
  Write-Host "== $name =="
  if (-not (Test-Path (Join-Path $dir "node_modules"))) {
    npm --prefix $dir ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed in $name" }
  }
  npm --prefix $dir run build
  if ($LASTEXITCODE -ne 0) { throw "build failed in $name" }
}

Write-Host "Built: app\dist (served at /) and dashboard\dist (served at /console/)."
