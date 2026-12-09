# Build the traveller app for Cloudflare Pages and deploy it (docs/DEPLOYMENT.md section 4).
# Needs: $env:VITE_API_URL set to the public API address (for example https://api.example.org), and a one-time
# `npx wrangler login`. VITE_API_URL is baked into the build; rebuild when the API address changes.
# Usage (repo root):
#   $env:VITE_API_URL = "https://api.<yourdomain>"
#   powershell -ExecutionPolicy Bypass -File scripts\deploy-pages.ps1 [-ProjectName orbis-app] [-Branch main]
param(
  [string]$ProjectName = "orbis-app",
  [string]$Branch = "main"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not $env:VITE_API_URL) {
  throw "Set VITE_API_URL first, for example: `$env:VITE_API_URL = 'https://api.example.org'"
}
if ($env:VITE_API_URL -notmatch '^https://') {
  Write-Warning "VITE_API_URL is not https: phones need HTTPS for install, location and notifications."
}

Write-Host "== building app/ for $($env:VITE_API_URL) =="
npm --prefix app ci
if ($LASTEXITCODE -ne 0) { throw "npm ci failed in app/" }
npm --prefix app run build  # token check, type check, vite build, service-worker precache
if ($LASTEXITCODE -ne 0) { throw "build failed in app/" }

Write-Host "== deploying app/dist to Cloudflare Pages project '$ProjectName' (branch $Branch) =="
npx --yes wrangler@4.168.0 pages deploy app/dist --project-name $ProjectName --branch $Branch
if ($LASTEXITCODE -ne 0) { throw "wrangler pages deploy failed (logged in? run: npx wrangler@4.168.0 login)" }

Write-Host "Deployed. Remember: the backend's CORS_ORIGINS and the simulator's SIM_CORS_ORIGINS must list the Pages address."
